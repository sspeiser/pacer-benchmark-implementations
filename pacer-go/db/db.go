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

	// Apply migrations
	if err := runMigrations(database); err != nil {
		return nil, fmt.Errorf("migrations: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

func runMigrations(db *sql.DB) error {
	return migratePointsToPercentage(db)
}

// migratePointsToPercentage converts test_results.points to test_results.percentage
func migratePointsToPercentage(db *sql.DB) error {
	// Check if points column still exists
	var columnExists bool
	err := db.QueryRow(`
		SELECT EXISTS(
			SELECT 1 FROM pragma_table_info('test_results') WHERE name = 'points'
		)
	`).Scan(&columnExists)
	if err != nil {
		return fmt.Errorf("check points column: %w", err)
	}

	if !columnExists {
		// Migration already applied
		return nil
	}

	// Begin transaction
	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	// Check if percentage column exists
	var percentageExists bool
	err = tx.QueryRow(`
		SELECT EXISTS(
			SELECT 1 FROM pragma_table_info('test_results') WHERE name = 'percentage'
		)
	`).Scan(&percentageExists)
	if err != nil {
		return err
	}

	if !percentageExists {
		// Add percentage column
		if _, err := tx.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
			return fmt.Errorf("add percentage column: %w", err)
		}
	}

	// Migrate data from points to percentage
	// Get all test_results with points that haven't been migrated yet
	rows, err := tx.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations treg ON treg.id = tr.test_registration_id
		JOIN tests t ON t.id = treg.test_id
		WHERE tr.points IS NOT NULL AND tr.percentage IS NULL
	`)
	if err != nil {
		return err
	}
	defer rows.Close()

	var unknownTestNums []string
	var outOfRangeResults []string
	for rows.Next() {
		var resultID int64
		var points int
		var testNum int
		if err := rows.Scan(&resultID, &points, &testNum); err != nil {
			return err
		}

		divisor := getDivisor(testNum)
		if divisor == 0 {
			// Unknown test number, leave as NULL
			unknownTestNums = append(unknownTestNums, fmt.Sprintf("id=%d (test %d, points=%d)", resultID, testNum, points))
			continue
		}

		pct := float64(points) / float64(divisor) * 100
		if pct < 0 || pct > 100 {
			// Out of range, but still store it with warning
			outOfRangeResults = append(outOfRangeResults, fmt.Sprintf("id=%d (test %d, points=%d → %.2f%%)", resultID, testNum, points, pct))
		}

		if _, err := tx.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, pct, resultID); err != nil {
			return err
		}
	}

	if err = rows.Err(); err != nil {
		return err
	}

	// Log warnings
	if len(unknownTestNums) > 0 {
		log.Printf("WARNING: %d test results have unknown test numbers and were not converted: %v", len(unknownTestNums), unknownTestNums)
	}
	if len(outOfRangeResults) > 0 {
		log.Printf("WARNING: %d test results converted to percentages outside 0-100 (data quality issue): %v", len(outOfRangeResults), outOfRangeResults)
	}

	// Drop points column
	if _, err := tx.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return fmt.Errorf("drop points column: %w", err)
	}

	if err := tx.Commit(); err != nil {
		return err
	}

	return nil
}

func getDivisor(testNum int) int {
	switch testNum {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return 0
	}
}
