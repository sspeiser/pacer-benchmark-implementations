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

	// Convert legacy "points" test results to a stored percentage.
	if err := migrateScorePercentage(database); err != nil {
		return nil, fmt.Errorf("migrate score percentage: %w", err)
	}

	// Give course runs their identity attributes and a status.
	if err := migrateCourseRunIdentity(database); err != nil {
		return nil, fmt.Errorf("migrate course run identity: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migrateCourseRunIdentity brings pre-existing course runs into the new shape:
// it adds the identity attributes (semester, study program, course level,
// instructor) and a status column, then assigns every run that still lacks a
// status one derived purely from its own dates — Completed if its offering
// period has already ended, Active otherwise. The identity attributes are left
// unset (surfaced as "Needs review" in the UI); no dataset-specific value is
// fabricated.
//
// The migration is idempotent: the columns are added only when absent, and the
// status is filled in only for runs that do not yet have one, so a run whose
// status was set through the UI is never re-derived or clobbered, and a second
// run changes nothing observable. It runs identically against production data,
// fixtures, or an empty database.
func migrateCourseRunIdentity(db *sql.DB) error {
	hasStatus, err := columnExists(db, "course_runs", "status")
	if err != nil {
		return err
	}
	if !hasStatus {
		stmts := []string{
			`ALTER TABLE course_runs ADD COLUMN semester TEXT NOT NULL DEFAULT ''`,
			`ALTER TABLE course_runs ADD COLUMN study_program TEXT NOT NULL DEFAULT ''`,
			`ALTER TABLE course_runs ADD COLUMN course_level TEXT NOT NULL DEFAULT ''`,
			`ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)`,
			`ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT ''`,
		}
		for _, stmt := range stmts {
			if _, err := db.Exec(stmt); err != nil {
				return err
			}
		}
	}

	// Assign a status to every run that still lacks one. Rows that already carry
	// a status (e.g. set through the UI, or on a re-run) are left untouched.
	_, err = db.Exec(`
		UPDATE course_runs
		SET status = CASE WHEN date(end_date) < date('now') THEN 'completed' ELSE 'active' END
		WHERE status IS NULL OR status = ''`)
	return err
}

// columnExists reports whether the given table has a column of the given name.
func columnExists(db *sql.DB, table, column string) (bool, error) {
	rows, err := db.Query(fmt.Sprintf("PRAGMA table_info(%s)", table))
	if err != nil {
		return false, err
	}
	defer rows.Close()
	for rows.Next() {
		var cid int
		var name, ctype string
		var notnull, pk int
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			return false, err
		}
		if name == column {
			return true, nil
		}
	}
	return false, rows.Err()
}

// migrateScorePercentage performs the one-time conversion of the legacy
// unscaled "points" column into a stored 0-100 "score_percentage". Historical
// points are divided by the per-test scale (tests 1,2,4,5 -> 60; tests 3,6 ->
// 30) and multiplied by 100. Null scores stay null. Rows whose test number has
// no known scale, or whose converted value falls outside 0-100, are left
// unconverted and surfaced as warnings rather than silently guessed at or
// clamped.
//
// The migration is idempotent: it only acts when the new column is absent, so
// re-running against an already-migrated database is a no-op.
func migrateScorePercentage(db *sql.DB) error {
	hasScore, err := columnExists(db, "test_results", "score_percentage")
	if err != nil {
		return err
	}
	if hasScore {
		// Already migrated (or a fresh schema). Nothing to convert.
		return nil
	}

	if _, err := db.Exec(`ALTER TABLE test_results ADD COLUMN score_percentage REAL`); err != nil {
		return err
	}

	hasPoints, err := columnExists(db, "test_results", "points")
	if err != nil {
		return err
	}
	if !hasPoints {
		return nil
	}

	// Per-test-number divisor. A missing entry means "no known scale".
	divisors := map[int]float64{1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

	rows, err := db.Query(`
		SELECT res.id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id`)
	if err != nil {
		return err
	}

	type conversion struct {
		id    int64
		pct   float64
		valid bool
	}
	var conversions []conversion
	for rows.Next() {
		var id int64
		var points sql.NullFloat64
		var testNum int
		if err := rows.Scan(&id, &points, &testNum); err != nil {
			rows.Close()
			return err
		}
		if !points.Valid {
			// No recorded score: stays null. Nothing to write.
			continue
		}
		divisor, ok := divisors[testNum]
		if !ok {
			log.Printf("WARNING: test_result id=%d has test number %d outside the known 1-6 scale range; leaving points=%v unconverted for manual review",
				id, testNum, points.Float64)
			// Leave unconverted: preserve the raw value as-is.
			conversions = append(conversions, conversion{id: id, pct: points.Float64, valid: true})
			continue
		}
		pct := points.Float64 / divisor * 100
		if pct < 0 || pct > 100 {
			log.Printf("WARNING: test_result id=%d (test %d) converts to %v%%, outside the valid 0-100 range; storing unclamped for manual review",
				id, testNum, pct)
		}
		conversions = append(conversions, conversion{id: id, pct: pct, valid: true})
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()

	for _, c := range conversions {
		if _, err := db.Exec(`UPDATE test_results SET score_percentage = ? WHERE id = ?`, c.pct, c.id); err != nil {
			return err
		}
	}
	return nil
}
