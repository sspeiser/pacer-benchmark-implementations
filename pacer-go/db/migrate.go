package db

import (
	"database/sql"
	"fmt"
	"log"
	"strings"
	"time"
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

// migrateCourseRuns adds identity fields to course_runs and sets status based on dates.
func migrateCourseRuns(database *sql.DB) error {
	needsMigration := false

	hasSemester, err := hasColumn(database, "course_runs", "semester")
	if err != nil {
		return err
	}
	if !hasSemester {
		needsMigration = true
	}

	if needsMigration {
		log.Println("Migrating course_runs: adding identity fields...")

		// Add new columns
		cols := []string{
			"semester TEXT",
			"study_program TEXT",
			"course_level TEXT",
			"instructor_id INTEGER REFERENCES users(id)",
			"status TEXT NOT NULL DEFAULT 'Active'",
		}
		for _, col := range cols {
		spIdx := strings.Index(col, " ")
		name := col[:spIdx]
		def := col[spIdx+1:]
			hasCol, err := hasColumn(database, "course_runs", name)
			if err != nil {
				return fmt.Errorf("check column %s: %w", name, err)
			}
			if !hasCol {
				sql := fmt.Sprintf("ALTER TABLE course_runs ADD COLUMN %s %s", name, def)
				if _, err := database.Exec(sql); err != nil {
					return fmt.Errorf("add column %s: %w", name, err)
				}
			}
		}

		// Set status based on end_date for existing runs
		now := time.Now()
		rows, err := database.Query(`SELECT id, end_date FROM course_runs`)
		if err != nil {
			return fmt.Errorf("query course_runs: %w", err)
		}
		defer rows.Close()

		for rows.Next() {
			var id int64
			var endDate string
			if err := rows.Scan(&id, &endDate); err != nil {
				return fmt.Errorf("scan course_run: %w", err)
			}

			endTime, err := time.Parse("2006-01-02", endDate)
			if err != nil {
				continue // leave as default if parsing fails
			}

			status := "Active"
			if endTime.Before(now) {
				status = "Completed"
			}

			if _, err := database.Exec(`UPDATE course_runs SET status = ? WHERE id = ?`, status, id); err != nil {
				return fmt.Errorf("update course_run %d: %w", id, err)
			}
		}

		log.Println("Migrated course_runs successfully")
	}

	return nil
}
