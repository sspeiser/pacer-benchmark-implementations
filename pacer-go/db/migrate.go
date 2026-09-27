package db

import (
	"database/sql"
	"fmt"
	"log"
)

// testScales maps a test's running number to the point scale it used to be
// graded on, before results were stored as percentages.
var testScales = map[int]float64{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// migrateTestResultPointsToPercentage converts the legacy `points` column of
// test_results into a `percentage` column (0-100). It is a no-op once the old
// column is gone, so it is safe to run on every startup.
func migrateTestResultPointsToPercentage(database *sql.DB) error {
	hasPoints, err := hasColumn(database, "test_results", "points")
	if err != nil {
		return err
	}
	if !hasPoints {
		return nil
	}

	hasPercentage, err := hasColumn(database, "test_results", "percentage")
	if err != nil {
		return err
	}
	if !hasPercentage {
		if _, err := database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
			return fmt.Errorf("add percentage column: %w", err)
		}
	}

	rows, err := database.Query(`
		SELECT res.id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL`)
	if err != nil {
		return fmt.Errorf("read legacy points: %w", err)
	}

	type conversion struct {
		id      int64
		percent float64
	}
	var converted []conversion
	var unmapped []int64
	var outOfRange []conversion

	for rows.Next() {
		var id int64
		var points float64
		var runningNumber int
		if err := rows.Scan(&id, &points, &runningNumber); err != nil {
			rows.Close()
			return fmt.Errorf("scan legacy points: %w", err)
		}
		scale, ok := testScales[runningNumber]
		if !ok {
			// No known scale — leave the value unconverted and flag it.
			unmapped = append(unmapped, id)
			converted = append(converted, conversion{id: id, percent: points})
			continue
		}
		percent := points / scale * 100
		if percent < 0 || percent > 100 {
			outOfRange = append(outOfRange, conversion{id: id, percent: percent})
		}
		converted = append(converted, conversion{id: id, percent: percent})
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return fmt.Errorf("read legacy points: %w", err)
	}
	rows.Close()

	for _, c := range converted {
		if _, err := database.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, c.percent, c.id); err != nil {
			return fmt.Errorf("write percentage for result %d: %w", c.id, err)
		}
	}

	if len(unmapped) > 0 {
		log.Printf("WARNING: test_results rows %v belong to tests outside numbers 1-6; no known point scale, values left unconverted — review by hand", unmapped)
	}
	for _, c := range outOfRange {
		log.Printf("WARNING: test_results row %d converts to %.4f%%, outside 0-100; stored unclamped — review by hand", c.id, c.percent)
	}

	if _, err := database.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return fmt.Errorf("drop points column: %w", err)
	}

	log.Printf("Migrated %d test result(s) from points to percentage", len(converted))
	return nil
}

// migrateCourseRunIdentity adds the identity attributes (semester, study
// program, course level, instructor) and the status to course_runs, and
// assigns every pre-existing run a status derived purely from its dates:
// Completed if its offering period has already ended, otherwise Active. The
// identity attributes are left unset (Needs review). It is idempotent: on a
// database that already has the columns and populated statuses it changes
// nothing.
func migrateCourseRunIdentity(database *sql.DB) error {
	hasStatus, err := hasColumn(database, "course_runs", "status")
	if err != nil {
		return err
	}
	if !hasStatus {
		// Old-shape table: add the new columns. status is added nullable so
		// pre-existing rows can be told apart from ones set through the UI.
		stmts := []string{
			`ALTER TABLE course_runs ADD COLUMN semester TEXT NOT NULL DEFAULT ''`,
			`ALTER TABLE course_runs ADD COLUMN study_program TEXT NOT NULL DEFAULT ''`,
			`ALTER TABLE course_runs ADD COLUMN course_level TEXT NOT NULL DEFAULT ''`,
			`ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER`,
			`ALTER TABLE course_runs ADD COLUMN status TEXT`,
		}
		for _, s := range stmts {
			if _, err := database.Exec(s); err != nil {
				return fmt.Errorf("alter course_runs: %w", err)
			}
		}
	}

	// Assign a status to every run that does not yet have one. This matches
	// only pre-existing rows (whose status is NULL/empty after the ALTER);
	// runs created through the UI always carry a status, so a second run of
	// this migration matches nothing.
	if _, err := database.Exec(`
		UPDATE course_runs
		SET status = CASE WHEN date(end_date) < date('now') THEN 'completed' ELSE 'active' END
		WHERE status IS NULL OR status = ''`); err != nil {
		return fmt.Errorf("assign course run status: %w", err)
	}

	return nil
}

func hasColumn(database *sql.DB, table, column string) (bool, error) {
	rows, err := database.Query(fmt.Sprintf("PRAGMA table_info(%s)", table))
	if err != nil {
		return false, fmt.Errorf("table_info(%s): %w", table, err)
	}
	defer rows.Close()
	for rows.Next() {
		var cid int
		var name, ctype string
		var notNull int
		var dflt sql.NullString
		var pk int
		if err := rows.Scan(&cid, &name, &ctype, &notNull, &dflt, &pk); err != nil {
			return false, err
		}
		if name == column {
			return true, nil
		}
	}
	return false, rows.Err()
}

func hasIndex(database *sql.DB, index string) (bool, error) {
	var count int
	err := database.QueryRow(
		"SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND name = ?",
		index,
	).Scan(&count)
	return count > 0, err
}

// migrateMultiRunEnrollment adds indexes that support multi-run enrollment
// queries. It is idempotent: runs create no-op IF NOT EXISTS guards so it is
// safe to call on every startup.
func migrateMultiRunEnrollment(database *sql.DB) error {
	indexes := []string{
		`CREATE INDEX IF NOT EXISTS idx_cre_user_run ON course_run_enrollments(user_id, course_run_id)`,
		`CREATE INDEX IF NOT EXISTS idx_cre_run ON course_run_enrollments(course_run_id)`,
	}
	for _, stmt := range indexes {
		if _, err := database.Exec(stmt); err != nil {
			return fmt.Errorf("multi-run index: %w", err)
		}
	}

	// Ensure course_run_enrollments has the is_demo column (nullable, defaults to 0).
	hasIsDemo, err := hasColumn(database, "course_run_enrollments", "is_demo")
	if err != nil {
		return err
	}
	if !hasIsDemo {
		if _, err := database.Exec(`ALTER TABLE course_run_enrollments ADD COLUMN is_demo INTEGER NOT NULL DEFAULT 0`); err != nil {
			return fmt.Errorf("add is_demo column: %w", err)
		}
	}

	return nil
}
