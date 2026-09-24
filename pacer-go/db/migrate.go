package db

import (
	"database/sql"
	"log"
)

// migrateTestResults adds the percentage column to test_results and converts
// existing points values to percentages based on each test's running_number.
func migrateTestResults(db *sql.DB) error {
	// Check if the percentage column already exists
	var hasPct bool
	err := db.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'percentage'`).Scan(&hasPct)
	if err != nil {
		log.Printf("migration: cannot check for percentage column: %v", err)
	}

	if !hasPct {
		if _, err := db.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
			log.Printf("migration: ALTER TABLE failed: %v", err)
		} else {
			log.Printf("migration: added percentage column")
		}
	}

	divisorMap := map[int]int{1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

	rows, err := db.Query(`
		SELECT res.id, t.course_id, t.running_number, res.points
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL`)
	if err != nil {
		log.Printf("migration: query error: %v", err)
		return err
	}

	type rowInfo struct {
		resultID      int64
		courseID      int64
		runningNumber int
		points        int
	}
	var pending []rowInfo
	for rows.Next() {
		var ri rowInfo
		rows.Scan(&ri.resultID, &ri.courseID, &ri.runningNumber, &ri.points)
		pending = append(pending, ri)
	}
	rows.Close()

	log.Printf("migration: %d rows found with points", len(pending))

	migrated := 0
	for _, ri := range pending {
		divisor, known := divisorMap[ri.runningNumber]
		if !known {
			log.Printf("warning: test_results.id=%d has points but the owning test (course %d, running_number=%d) is outside 1-6; skipping conversion", ri.resultID, ri.courseID, ri.runningNumber)
			continue
		}

		pctVal := float64(ri.points) / float64(divisor) * 100.0

		if _, err := db.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, pctVal, ri.resultID); err != nil {
			log.Printf("error migrating test_results.id=%d: %v", ri.resultID, err)
		} else {
			migrated++
			log.Printf("migrated test_results.id=%d: %d/%d * 100 = %.4f%%", ri.resultID, ri.points, divisor, pctVal)
		}
	}

	log.Printf("migration complete: %d rows converted", migrated)
	return nil
}
