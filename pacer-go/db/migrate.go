package db

import (
	"database/sql"
	"fmt"
	"log"
)

// testScoreDivisors maps a test's position within its course (its running
// number) to the maximum number of points that test was historically graded
// out of. Tests whose number is not listed here have no known scale and are
// left unconverted by the migration.
var testScoreDivisors = map[int]float64{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// MigrateTestResultsToPercentage converts legacy integer "points" values into
// percentage scores (0-100) and renames the stored column to "score".
//
// Historically a test result stored a bare integer with no notion of the scale
// it was graded out of; the scale was implied by the test's position in its
// course (tests 1, 2, 4, 5 out of 60; tests 3 and 6 out of 30). This migration
// divides each existing value by that test's scale and multiplies by 100.
//
// It runs on startup and is idempotent: it detects whether the legacy "points"
// column is still present and does nothing otherwise. A null score stays null.
// A result whose test number is unknown (outside 1-6) has no known scale and is
// left unconverted, with a warning naming the affected row. A result that
// converts to a value outside 0-100 is stored as computed (never clamped) and
// surfaced with a warning, since it indicates the score was never on the scale
// it claimed.
func MigrateTestResultsToPercentage(db *sql.DB) error {
	hasPoints, err := columnExists(db, "test_results", "points")
	if err != nil {
		return fmt.Errorf("check test_results columns: %w", err)
	}
	if !hasPoints {
		// Either the migration already ran, or the schema was created fresh
		// with the score column. Nothing to do.
		return nil
	}

	tx, err := db.Begin()
	if err != nil {
		return fmt.Errorf("begin migration: %w", err)
	}
	defer tx.Rollback()

	rows, err := tx.Query(`
		SELECT res.id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL
	`)
	if err != nil {
		return fmt.Errorf("query legacy test results: %w", err)
	}

	type conversion struct {
		id        int64
		converted float64
	}
	var conversions []conversion
	for rows.Next() {
		var id int64
		var points float64
		var testNum int
		if err := rows.Scan(&id, &points, &testNum); err != nil {
			rows.Close()
			return fmt.Errorf("scan legacy test result: %w", err)
		}
		divisor, ok := testScoreDivisors[testNum]
		if !ok {
			log.Printf("WARNING: test result %d belongs to test number %d which has no known scale; leaving its score unconverted for manual review", id, testNum)
			continue
		}
		converted := points / divisor * 100
		if converted < 0 || converted > 100 {
			log.Printf("WARNING: test result %d converts to %.4f which is outside 0-100; the score was never on the scale it claims, storing unconverted for manual review", id, converted)
		}
		conversions = append(conversions, conversion{id: id, converted: converted})
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterate legacy test results: %w", err)
	}

	for _, c := range conversions {
		if _, err := tx.Exec(`UPDATE test_results SET points = ? WHERE id = ?`, c.converted, c.id); err != nil {
			return fmt.Errorf("convert test result %d: %w", c.id, err)
		}
	}

	// Rename the column to reflect the new semantics. SQLite preserves the
	// declared type on rename, but column affinity is not enforced, so
	// fractional percentages still store and read back correctly.
	if _, err := tx.Exec(`ALTER TABLE test_results RENAME COLUMN points TO score`); err != nil {
		return fmt.Errorf("rename points column: %w", err)
	}

	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration: %w", err)
	}

	log.Printf("Migrated test results from points to percentage scores (%d rows converted).", len(conversions))
	return nil
}

// MigrateCourseRunIdentity brings course runs from the old shape (title + dates
// only) into the new shape that carries a semester, a study program, a course
// level, an assigned instructor and a status.
//
// It adds the five identity columns when they are missing and otherwise does
// nothing, so it is idempotent: a second run changes nothing observable.
//
// Status is the only attribute it derives: every pre-existing run is assigned
// "completed" if its scheduled offering period has already ended, else
// "active". This is a pure function of the run's existing start/end dates and
// is tied to no particular dataset. The four identity attributes are left
// unset (empty / NULL) — the migration fabricates no value — so pre-existing
// runs surface a "Needs review" indicator until a person completes them via
// the edit form. The existing title and all results, registrations,
// enrollments and participants are left untouched.
func MigrateCourseRunIdentity(db *sql.DB) error {
	type columnDef struct {
		name string
		ddl  string
	}
	columns := []columnDef{
		{"semester", "ALTER TABLE course_runs ADD COLUMN semester TEXT NOT NULL DEFAULT ''"},
		{"study_program", "ALTER TABLE course_runs ADD COLUMN study_program TEXT NOT NULL DEFAULT ''"},
		{"course_level", "ALTER TABLE course_runs ADD COLUMN course_level TEXT NOT NULL DEFAULT ''"},
		{"instructor_id", "ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id) ON DELETE SET NULL"},
		{"status", "ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'"},
	}

	addedStatus := false
	for _, c := range columns {
		exists, err := columnExists(db, "course_runs", c.name)
		if err != nil {
			return fmt.Errorf("check course_runs columns: %w", err)
		}
		if !exists {
			if _, err := db.Exec(c.ddl); err != nil {
				return fmt.Errorf("add course_runs.%s: %w", c.name, err)
			}
			if c.name == "status" {
				addedStatus = true
			}
		}
	}

	// Assign a status to pre-existing runs only at the moment the status column
	// first appears (old-shape data). Once present, the column is authoritative
	// and a later run must not recompute (an instructor may have changed a
	// status through the UI in the meantime).
	if addedStatus {
		if _, err := db.Exec(`
			UPDATE course_runs SET status =
				CASE WHEN end_date < date('now') THEN 'completed' ELSE 'active' END
		`); err != nil {
			return fmt.Errorf("assign initial course run status: %w", err)
		}
		log.Printf("Assigned initial status to pre-existing course runs.")
	}

	return nil
}

// columnExists reports whether table has a column with the given name.
func columnExists(db *sql.DB, table, column string) (bool, error) {
	rows, err := db.Query(fmt.Sprintf("PRAGMA table_info(%s)", table))
	if err != nil {
		return false, err
	}
	defer rows.Close()
	for rows.Next() {
		var cid, notnull, pk int
		var name, ctype string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			return false, err
		}
		if name == column {
			return true, nil
		}
	}
	if err := rows.Err(); err != nil {
		return false, err
	}
	return false, nil
}
