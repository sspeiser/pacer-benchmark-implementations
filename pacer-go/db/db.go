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

// knownDivisors maps a test's running_number (per course) to its divisor.
// Tests 1,2,4,5 were graded out of 60; tests 3,6 out of 30.
var knownDivisors = map[int]int{
	1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30,
}

var DB *sql.DB

// Open initializes the SQLite database connection with pragmas and schema.
func Open(path string) (*sql.DB, error) {
	dsn := fmt.Sprintf("file:%s?_pragma=journal_mode(WAL)&_pragma=foreign_keys(1)&_pragma=busy_timeout(5000)", path)
	database, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, fmt.Errorf("open db: %w", err)
	}

	// Apply schema (CREATE TABLE IF NOT EXISTS — safe to run multiple times).
	if _, err := database.Exec(schemaSQL); err != nil {
		return nil, fmt.Errorf("apply schema: %w", err)
	}

	database.SetMaxOpenConns(10)

	// Ensure the percentage column exists.
	hasPct, _ := hasPercentageColumn(database)
	if !hasPct {
		log.Printf("[db] adding percentage REAL column to test_results")
		if _, err := database.Exec("ALTER TABLE test_results ADD COLUMN percentage REAL"); err != nil {
			return nil, fmt.Errorf("add percentage column: %w", err)
		}
		hasPct = true // now it exists
	}

	// Run migration.
	if err := migratePointstoPercentage(database); err != nil {
		return nil, fmt.Errorf("migration: %w", err)
	}

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

func hasPercentageColumn(db *sql.DB) (bool, error) {
	var count int
	err := db.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'percentage'`).Scan(&count)
	if err != nil {
		return false, fmt.Errorf("query pragma: %w", err)
	}
	log.Printf("[db] has_percentage_column count=%d", count)
	return count > 0, nil
}

func migratePointstoPercentage(db *sql.DB) error {
	hasPct, err := hasPercentageColumn(db)
	if err != nil {
		return fmt.Errorf("check percentage column: %w", err)
	}
	if !hasPct {
		log.Printf("[migrate] no percentage column found, skipping migration")
		return nil
	}

	var needsConversion int
	err = db.QueryRow(`
		SELECT COUNT(*) FROM test_results r
		JOIN test_registrations tr ON tr.id = r.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE r.percentage IS NULL AND r.points IS NOT NULL`).Scan(&needsConversion)
	if err != nil {
		return fmt.Errorf("count rows needing conversion: %w", err)
	}
	log.Printf("[migrate] needsConversion=%d", needsConversion)
	if needsConversion == 0 {
		return nil
	}

	log.Printf("[migrate] converting %d old point values to percentages…", needsConversion)

	rows, err := db.Query(`
		SELECT r.id, t.course_id, t.running_number, r.points
		FROM test_results r
		JOIN test_registrations tr ON tr.id = r.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE r.percentage IS NULL AND r.points IS NOT NULL
		ORDER BY r.id`)
	if err != nil {
		return fmt.Errorf("query rows for migration: %w", err)
	}
	defer rows.Close()

	var warnings []string
	converted := 0

	for rows.Next() {
		var resID int64
		var courseID, testNum, ptsInt int64
		if err := rows.Scan(&resID, &courseID, &testNum, &ptsInt); err != nil {
			warnings = append(warnings, fmt.Sprintf("  result %d: scan error: %v", resID, err))
			continue
		}

		divisor, ok := knownDivisors[int(testNum)]
		if !ok {
			warnings = append(warnings, fmt.Sprintf("  result %d (course=%d, test #%d): points=%d — no known divisor",
				resID, courseID, testNum, ptsInt))
			continue
		}

		percentage := float64(ptsInt) / float64(divisor) * 100.0
		log.Printf("[migrate] row %d: test#%d points=%d → percentage=%.2f", resID, testNum, ptsInt, percentage)

		if _, err := db.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, percentage, resID); err != nil {
			warnings = append(warnings, fmt.Sprintf("  result %d: update error: %v", resID, err))
			continue
		}
		converted++
	}

	if len(warnings) > 0 {
		log.Printf("[migrate] skipped with warnings:")
		for _, w := range warnings {
			log.Printf("  %s", w)
		}
	}
	log.Printf("[migrate] done. converted=%d warnings=%d", converted, len(warnings))

	return nil
}
