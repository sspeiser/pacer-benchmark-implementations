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

	if err := migrateTestResultScores(database); err != nil {
		return nil, fmt.Errorf("migrate test result scores: %w", err)
	}

	if err := migrateCourseRunIdentity(database); err != nil {
		return nil, fmt.Errorf("migrate course run identity: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migrateTestResultScores converts the legacy test_results.points column
// (an unscaled integer whose maximum depended on the test's running number:
// tests 1, 2, 4, 5 were out of 60, tests 3 and 6 out of 30) into a 0-100
// percentage stored in test_results.score_percentage. Renaming the column is
// what makes the migration a one-time, idempotent operation: once the points
// column is gone there is nothing left to convert.
func migrateTestResultScores(database *sql.DB) error {
	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return err
	}
	hasPoints := false
	for rows.Next() {
		var cid, notNull, pk int
		var name, colType string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &colType, &notNull, &dflt, &pk); err != nil {
			rows.Close()
			return err
		}
		if name == "points" {
			hasPoints = true
		}
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return err
	}
	if !hasPoints {
		return nil
	}

	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	// A test numbered outside 1-6 has no known scale; leave those rows
	// unconverted and surface them for review by hand.
	unmapped, err := tx.Query(`
		SELECT res.id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL AND t.running_number NOT BETWEEN 1 AND 6`)
	if err != nil {
		return err
	}
	for unmapped.Next() {
		var id, points, runningNumber int64
		if err := unmapped.Scan(&id, &points, &runningNumber); err != nil {
			unmapped.Close()
			return err
		}
		log.Printf("WARNING: test_results row %d not converted to a percentage: test number %d has no known points scale (raw points value %d kept as-is, review by hand)",
			id, runningNumber, points)
	}
	unmapped.Close()
	if err := unmapped.Err(); err != nil {
		return err
	}

	if _, err := tx.Exec(`
		UPDATE test_results SET points = points * 100.0 / (
			SELECT CASE WHEN t.running_number IN (3, 6) THEN 30.0 ELSE 60.0 END
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			WHERE tr.id = test_results.test_registration_id
		)
		WHERE points IS NOT NULL AND test_registration_id IN (
			SELECT tr.id FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			WHERE t.running_number BETWEEN 1 AND 6
		)`); err != nil {
		return err
	}

	// A converted value outside 0-100 means the score was never on the scale
	// it claims. Deliberately not clamped: store the formula's output and
	// surface it as a data-quality problem.
	outOfRange, err := tx.Query(`
		SELECT res.id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL
		  AND t.running_number BETWEEN 1 AND 6
		  AND (res.points < 0 OR res.points > 100)`)
	if err != nil {
		return err
	}
	for outOfRange.Next() {
		var id, runningNumber int64
		var pct float64
		if err := outOfRange.Scan(&id, &pct, &runningNumber); err != nil {
			outOfRange.Close()
			return err
		}
		log.Printf("WARNING: test_results row %d converts to %v%% (test number %d), outside 0-100: the original points value was not on this test's scale, review by hand",
			id, pct, runningNumber)
	}
	outOfRange.Close()
	if err := outOfRange.Err(); err != nil {
		return err
	}

	if _, err := tx.Exec(`ALTER TABLE test_results RENAME COLUMN points TO score_percentage`); err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return err
	}
	log.Printf("Migrated test_results.points to score_percentage (0-100)")
	return nil
}

// migrateCourseRunIdentity adds the identity attributes (semester, study
// program, course level, instructor) and the status column to course_runs.
// The identity attributes are deliberately left unset — they carry meaning the
// old data does not determine, and are entered by a person through the edit
// form afterward. Status is backfilled from the run's own dates: a run whose
// offering period has already ended is completed, any other is active. The
// column checks make the migration idempotent: a second run finds every
// column present and changes nothing.
func migrateCourseRunIdentity(database *sql.DB) error {
	rows, err := database.Query(`PRAGMA table_info(course_runs)`)
	if err != nil {
		return err
	}
	existing := map[string]bool{}
	for rows.Next() {
		var cid, notNull, pk int
		var name, colType string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &colType, &notNull, &dflt, &pk); err != nil {
			rows.Close()
			return err
		}
		existing[name] = true
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return err
	}

	columns := []struct{ name, ddl string }{
		{"semester", `ALTER TABLE course_runs ADD COLUMN semester TEXT`},
		{"study_program", `ALTER TABLE course_runs ADD COLUMN study_program TEXT`},
		{"course_level", `ALTER TABLE course_runs ADD COLUMN course_level TEXT`},
		{"instructor_id", `ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)`},
		{"status", `ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'`},
	}
	statusAdded := false
	for _, col := range columns {
		if existing[col.name] {
			continue
		}
		if _, err := database.Exec(col.ddl); err != nil {
			return err
		}
		if col.name == "status" {
			statusAdded = true
		}
	}
	if statusAdded {
		if _, err := database.Exec(`
			UPDATE course_runs SET status = CASE
				WHEN date(end_date) < date('now') THEN 'completed'
				ELSE 'active'
			END`); err != nil {
			return err
		}
		log.Printf("Migrated course_runs to identity-bearing shape (status backfilled from dates)")
	}
	return nil
}
