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

	// Run migration from points to percentage scores if needed
	migratePointsToPercentage(database)

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToPercentage converts the legacy points column to percentage scores.
// It is idempotent: safe to run multiple times.
func migratePointsToPercentage(database *sql.DB) {
	// Check if migration has already been applied by looking for the score column
	var schemaExists int
	err := database.QueryRow(`
		SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'score'
	`).Scan(&schemaExists)
	if err != nil {
		log.Printf("Migration check failed: %v", err)
		return
	}
	if schemaExists > 0 {
		// score column already exists, migration already applied
		log.Println("Scoring migration already applied. Skipping.")
		return
	}

	log.Println("Applying scoring migration: points → percentage...")

	// Add the new score column as REAL (nullable)
	_, err = database.Exec(`ALTER TABLE test_results ADD COLUMN score REAL`)
	if err != nil {
		log.Printf("Warning: could not add score column: %v", err)
		return
	}

	// Convert points to percentage based on test's running_number.
	// Divisors per spec:
	//   Test 1,2,4,5 → divisor 60
	//   Test 3,6 → divisor 30
	// Results with points=NULL stay NULL
	// Results for unmapped test numbers (outside 1-6) are left unconverted and logged.

	rows, err := database.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations trg ON trg.id = tr.test_registration_id
		JOIN tests t ON t.id = trg.test_id`)
	if err != nil {
		log.Printf("Migration query failed: %v", err)
		return
	}
	defer rows.Close()

	warnings := []string{}
	for rows.Next() {
		var resultID int64
		var points sql.NullInt64
		var runningNumber int
		if err := rows.Scan(&resultID, &points, &runningNumber); err != nil {
			continue
		}

		// If no points recorded, skip (stays NULL)
		if !points.Valid {
			continue
		}

		pointsVal := float64(points.Int64)
		var divisor float64

		switch runningNumber {
		case 1, 2, 4, 5:
			divisor = 60.0
		case 3, 6:
			divisor = 30.0
		default:
			// Unknown test number – do not guess
			warnings = append(warnings,
				fmt.Sprintf("result id=%d: test running_number=%d has no known scale, leaving unconverted (points=%g)",
					resultID, runningNumber, pointsVal))
			continue
		}

		percentage := pointsVal / divisor * 100.0

		// Check if result is outside 0-100 (data quality issue)
		if percentage < 0 || percentage > 100 {
			warnings = append(warnings,
				fmt.Sprintf("result id=%d: converted percentage %g is outside 0-100 (points=%g, test_num=%d) — NOT CLAMPED",
					resultID, percentage, pointsVal, runningNumber))
		}

		// Apply the conversion
		_, err = database.Exec(`UPDATE test_results SET score = ? WHERE id = ?`, percentage, resultID)
		if err != nil {
			log.Printf("Warning: could not update result %d: %v", resultID, err)
		}
	}

	// Log warnings if any
	for _, w := range warnings {
		log.Printf("MIGRATION WARNING: %s", w)
	}

	log.Println("Scoring migration complete.")
}
