package db

import (
	"database/sql"
	_ "embed"
	"fmt"
	"log"

	_ "modernc.org/sqlite"
)

//go:embed schema.sql
var schemaSQL string

var DB *sql.DB

// Open initializes the SQLite database connection with pragmas and schema.
func Open(path string) (*sql.DB, error) {
	// Pragmas are passed via the DSN so that every pooled connection gets
	// them applied, not just the first one. A pool size of 1 previously
	// self-deadlocked whenever a handler issued a query while an outer
	// *sql.Rows from an earlier query was still open.
	dsn := fmt.Sprintf("file:%s?_pragma=journal_mode(WAL)&_pragma=foreign_keys(1)&_pragma=busy_timeout(5000)", path)
	database, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, fmt.Errorf("open db: %w", err)
	}

	// Apply schema
	if _, err := database.Exec(schemaSQL); err != nil {
		return nil, fmt.Errorf("apply schema: %w", err)
	}
	if err := migrateTestResultPercentages(database); err != nil {
		return nil, fmt.Errorf("migrate test result percentages: %w", err)
	}
	if err := migrateCourseRunIdentity(database); err != nil {
		return nil, fmt.Errorf("migrate course run identity: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migrateTestResultPercentages converts the legacy points column exactly once.
// The renamed column is also the migration marker, making this safe on every startup.
// migrateCourseRunIdentity adds identity fields to databases created before course
// runs became addressable entities.  The presence of status is the marker: only
// rows already present when it is added need their status derived.
func migrateCourseRunIdentity(database *sql.DB) error {
	rows, err := database.Query(`PRAGMA table_info(course_runs)`)
	if err != nil {
		return err
	}
	defer rows.Close()
	columns := map[string]bool{}
	for rows.Next() {
		var cid, notNull, pk int
		var name, typ string
		var def any
		if err := rows.Scan(&cid, &name, &typ, &notNull, &def, &pk); err != nil {
			return err
		}
		columns[name] = true
	}
	if err := rows.Err(); err != nil {
		return err
	}
	// Identity values intentionally remain NULL for old runs: they cannot be
	// reliably inferred from dates or enrolments.
	for _, change := range []struct{ name, sql string }{
		{"semester", `ALTER TABLE course_runs ADD COLUMN semester TEXT`},
		{"study_program", `ALTER TABLE course_runs ADD COLUMN study_program TEXT`},
		{"course_level", `ALTER TABLE course_runs ADD COLUMN course_level TEXT`},
		{"instructor_id", `ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id) ON DELETE SET NULL`},
	} {
		if !columns[change.name] {
			if _, err := database.Exec(change.sql); err != nil {
				return err
			}
		}
	}
	if !columns["status"] {
		if _, err := database.Exec(`ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'`); err != nil {
			return err
		}
		_, err := database.Exec(`UPDATE course_runs SET status = CASE WHEN end_date < date('now') THEN 'completed' ELSE 'active' END`)
		return err
	}
	return nil
}

func migrateTestResultPercentages(database *sql.DB) error {
	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return err
	}
	defer rows.Close()

	hasPoints := false
	for rows.Next() {
		var cid int
		var name, typ string
		var notNull, pk int
		var defaultValue any
		if err := rows.Scan(&cid, &name, &typ, &notNull, &defaultValue, &pk); err != nil {
			return err
		}
		if name == "points" {
			hasPoints = true
		}
	}
	if err := rows.Err(); err != nil || !hasPoints {
		return err
	}

	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if _, err := tx.Exec(`ALTER TABLE test_results RENAME COLUMN points TO percentage`); err != nil {
		return err
	}
	// Only the historically defined test numbers have a known points scale.
	if _, err := tx.Exec(`
		UPDATE test_results
		SET percentage = percentage * 100.0 / CASE t.running_number
			WHEN 1 THEN 60 WHEN 2 THEN 60 WHEN 3 THEN 30
			WHEN 4 THEN 60 WHEN 5 THEN 60 WHEN 6 THEN 30 END
		FROM test_registrations tr JOIN tests t ON t.id = tr.test_id
		WHERE test_results.test_registration_id = tr.id
		  AND test_results.percentage IS NOT NULL
		  AND t.running_number BETWEEN 1 AND 6`); err != nil {
		return err
	}
	// Unmapped and out-of-range values are deliberately retained for manual review.
	warnings, err := tx.Query(`
		SELECT res.id, t.running_number, res.percentage
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.percentage IS NOT NULL
		  AND (t.running_number NOT BETWEEN 1 AND 6 OR res.percentage < 0 OR res.percentage > 100)`)
	if err != nil {
		return err
	}
	defer warnings.Close()
	for warnings.Next() {
		var id int64
		var number int
		var percentage float64
		if err := warnings.Scan(&id, &number, &percentage); err != nil {
			return err
		}
		log.Printf("WARNING: test result %d (test #%d) needs score review: percentage=%g", id, number, percentage)
	}
	if err := warnings.Err(); err != nil {
		return err
	}
	return tx.Commit()
}
