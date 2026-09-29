package db

import (
	"database/sql"
	"fmt"
	"log"
	"strconv"
	"strings"
)

func tableColumns(database *sql.DB, table string) (map[string]bool, error) {
	cols := make(map[string]bool)
	rows, err := database.Query("PRAGMA table_info(" + table + ")")
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var cid, notnull, pk int
		var name, ctype string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			return nil, err
		}
		cols[name] = true
	}
	return cols, rows.Err()
}

// Migrate converts the legacy unscaled `points` test results into a 0-100
// percentage in the `score` column, using the historical scale of each
// test's running number: tests 1, 2, 4 and 5 out of 60 points, tests 3
// and 6 out of 30.
//
// - Results without a score stay null.
// - Results on tests with no known scale (running number outside 1-6) are
//   left UNCONVERTED (original value preserved, nothing divided away) and
//   surfaced with a warning for manual review.
// - Results that convert outside 0-100 are stored exactly as the formula
//   produces — never clamped — and surfaced with a warning.
//
// The migration is idempotent: once the legacy column is gone, or every
// legacy row carries a score, it is a no-op.
func Migrate(database *sql.DB) error {
	cols, err := tableColumns(database, "test_results")
	if err != nil {
		return fmt.Errorf("inspect test_results: %w", err)
	}
	if !cols["points"] {
		return nil // fresh database or already migrated
	}
	if !cols["score"] {
		if _, err := database.Exec(`ALTER TABLE test_results ADD COLUMN score REAL`); err != nil {
			return fmt.Errorf("add test_results.score: %w", err)
		}
	}

	log.Printf("Migration: converting legacy test_results.points to a 0-100 percentage score")

	// Convert results whose test has a known historical scale.
	conversions := []struct {
		scale float64
		nums  string
	}{
		{60, "1, 2, 4, 5"},
		{30, "3, 6"},
	}
	for _, c := range conversions {
		if _, err := database.Exec(`
			UPDATE test_results SET score = points * 100.0 / ` + strconv.FormatFloat(c.scale, 'f', -1, 64) + `
			WHERE score IS NULL AND points IS NOT NULL
			  AND test_registration_id IN (
				  SELECT tr.id FROM test_registrations tr
				  JOIN tests t ON t.id = tr.test_id
				  WHERE t.running_number IN (` + c.nums + `))`,
		); err != nil {
			return fmt.Errorf("convert test_results (scale %v): %w", c.scale, err)
		}
	}

	// Results on tests with no known scale: keep the recorded value
	// unconverted (preserving it in `score` so it survives the legacy
	// column drop) and name the affected rows in a warning.
	var unmappedIDs []int64
	var unmappedRows []string
	rows, err := database.Query(`
		SELECT tr.id, tr.test_registration_id, COALESCE(t.running_number, -1), tr.points
		FROM test_results tr
		LEFT JOIN test_registrations reg ON reg.id = tr.test_registration_id
		LEFT JOIN tests t ON t.id = reg.test_id
		WHERE tr.points IS NOT NULL AND tr.score IS NULL
		  AND (t.running_number IS NULL
		       OR t.running_number NOT BETWEEN 1 AND 6)`)
	if err != nil {
		return fmt.Errorf("find results without known scale: %w", err)
	}
	for rows.Next() {
		var resultID, regID, points int64
		var runningNumber int
		if err := rows.Scan(&resultID, &regID, &runningNumber, &points); err == nil {
			unmappedIDs = append(unmappedIDs, resultID)
			unmappedRows = append(unmappedRows, fmt.Sprintf("result id=%d (registration id=%d, test #%d, %d)", resultID, regID, runningNumber, points))
		}
	}
	rowsErr := rows.Err()
	rows.Close()
	if rowsErr != nil {
		return fmt.Errorf("scan results without known scale: %w", rowsErr)
	}
	if len(unmappedRows) > 0 {
		log.Printf("WARNING (migration): %d test result(s) on tests with no known scale (1-6) left UNCONVERTED for manual review: %s",
			len(unmappedRows), strings.Join(unmappedRows, "; "))
		if len(unmappedIDs) > 0 {
			marks := make([]string, len(unmappedIDs))
			args := make([]any, len(unmappedIDs))
			for i, id := range unmappedIDs {
				marks[i] = "?"
				args[i] = id
			}
			if _, err := database.Exec(`
				UPDATE test_results SET score = points WHERE id IN (` + strings.Join(marks, ", ") + `)`,
				args...); err != nil {
				return fmt.Errorf("preserve unconverted results: %w", err)
			}
		}
	}

	// Surface (but do not clamp) scores outside 0-100: the evidence that
	// something is wrong must not be destroyed silently.
	if rows, err := database.Query(`
		SELECT id, score FROM test_results
		WHERE score IS NOT NULL AND (score < 0 OR score > 100)`); err != nil {
		return fmt.Errorf("check score ranges: %w", err)
	} else {
		count := 0
		for rows.Next() {
			var id int64
			var score float64
			if rows.Scan(&id, &score) == nil {
				count++
				log.Printf("WARNING (migration): test result id=%d is %s, outside 0-100 — likely the original score was never on its test's scale; stored as-is, please review",
					id, strconv.FormatFloat(score, 'f', -1, 64))
			}
		}
		rows.Close()
		_ = count
	}

	// Drop the legacy column; every value now lives in `score`.
	if _, err := database.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		log.Printf("WARNING (migration): could not drop legacy test_results.points column: %v", err)
	}
	return nil
}

