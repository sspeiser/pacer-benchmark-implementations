package db

import (
	"database/sql"
	"fmt"
	"log"
)

// knownDivisors maps a test's running_number position within its course to the
// divisor used for the legacy points scale.
var knownDivisors = map[int]int{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// MigrateTestResults converts existing test-result "points" (legacy) to
// percentages in the range 0-100. The function is idempotent and safe on a
// database that already contains historical data.
func MigrateTestResults(db *sql.DB) error {
	// Idempotency check
	var count int
	err := db.QueryRow(`SELECT COUNT(*) FROM test_results_migration`).Scan(&count)
	if err == nil && count > 0 {
		log.Println("test_results migration: already applied, skipping.")
		return nil
	}

	log.Println("test_results migration: starting …")

	// Check if the 'percentage' column already exists.
	colRows, err := db.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return fmt.Errorf("migration columns: %w", err)
	}
	var hasPercentage bool
	for colRows.Next() {
		var cid int
		var cname string
		colRows.Scan(&cid, &cname, nil, nil, nil, nil)
		if cname == "percentage" {
			hasPercentage = true
		}
	}
	colRows.Close()

	// Phase 1: add percentage column if missing.
	if !hasPercentage {
		log.Println("test_results migration: adding 'percentage' REAL column …")
		db.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`)
	}

	// Phase 2: migrate existing course/test data points → percentage for mapped tests.
	warnings := []string{}
	migratedRow := 0

	// Load all courses.
	courseRows, err := db.Query(`SELECT id, title FROM courses ORDER BY id`)
	if err != nil {
		return fmt.Errorf("migration courses: %w", err)
	}
	type courseEntry struct{ id int64; name string }
	var courses []courseEntry
	for courseRows.Next() {
		var c courseEntry
		courseRows.Scan(&c.id, &c.name)
		courses = append(courses, c)
	}
	courseRows.Close()

	if len(courses) == 0 {
		db.Exec(`INSERT INTO test_results_migration (migrated_at) VALUES (CURRENT_TIMESTAMP)`)
		log.Println("test_results migration: no courses; done.")
		return nil
	}

	for _, c := range courses {
		// Load tests for this course in running_number order.
		testRows, err := db.Query(
			`SELECT id, running_number FROM tests WHERE course_id = ? ORDER BY running_number ASC`, c.id)
		if err != nil {
			warnings = append(warnings, fmt.Sprintf("%s: cannot list tests: %v", c.name, err))
			continue
		}

		type testEntry struct{ id int64; position int }
		var tests []testEntry
		for testRows.Next() {
			var t testEntry
			testRows.Scan(&t.id, &t.position)
			tests = append(tests, t)
		}
		testRows.Close()

		if len(tests) == 0 {
			continue
		}
		log.Printf("test_results migration: course=%q tests=%d", c.name, len(tests))

		for _, t := range tests {
			divisor, known := knownDivisors[t.position]
			if !known {
				warnings = append(warnings, fmt.Sprintf(
					"%s test #%d — no known scale; leaving results unconverted", c.name, t.position))
				continue
			}

			// Get all test_results belonging to registrations of this test.
			resultRows, err := db.Query(`
				SELECT res.id,res.points FROM test_results res
				JOIN test_registrations tr ON tr.id = res.test_registration_id
				WHERE tr.test_id = ? AND res.points IS NOT NULL`, t.id)
			if err != nil {
				warnings = append(warnings, fmt.Sprintf("%s test #%d: %v", c.name, t.position, err))
				continue
			}

			type rowInfo struct{ id int64; pts float64 }
			var rowsToUpdate []rowInfo
			for resultRows.Next() {
				var r rowInfo
				resultRows.Scan(&r.id, &r.pts)
				rowsToUpdate = append(rowsToUpdate, r)
			}
			resultRows.Close()

			if len(rowsToUpdate) == 0 {
				continue
			}

			log.Printf("  test #%d (%s): %d row(s)", t.position, c.name, len(rowsToUpdate))

			for _, r := range rowsToUpdate {
				pct := (r.pts / float64(divisor)) * 100.0
				_, err = db.Exec(
					`UPDATE test_results SET percentage=? WHERE id=?`, pct, r.id)
				if err != nil {
					warnings = append(warnings, fmt.Sprintf("%s test #%d row %d: %v", c.name, t.position, r.id, err))
					continue
				}
				migratedRow++

				// Flag values that fall outside 0-100.
				if pct < 0 || pct > 100 {
					warnings = append(warnings, fmt.Sprintf(
						"%s test #%d row %d: %.2f%% (points=%.2f → out of range)", c.name, t.position, r.id, pct, r.pts))
				}
			}
		}
	}

	log.Printf("test_results migration: migrated=%d rows", migratedRow)
	for _, w := range warnings {
		log.Printf("  WARN: %s", w)
	}

	db.Exec(`INSERT INTO test_results_migration (migrated_at) VALUES (CURRENT_TIMESTAMP)`)
	log.Println("test_results migration: complete.")
	return nil
}
