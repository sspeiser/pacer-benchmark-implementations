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

	// Migrate old "points" column to "percentage" if needed
	migratePointsToPercentage(database)

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToPercentage converts the old integer points column to percentage.
// Divisors: tests 1,2,4,5 use 60; tests 3,6 use 30. Tests outside 1-6 are left
// unconverted with a warning. Null points stay null.
func migratePointsToPercentage(db *sql.DB) {
	// Check if old "points" column exists and "percentage" does not
	var colExists int
	err := db.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'`).Scan(&colExists)
	if err != nil || colExists == 0 {
		return // already migrated or new DB
	}

	err = db.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'percentage'`).Scan(&colExists)
	if err == nil && colExists > 0 {
		return // percentage column already exists — nothing to do
	}

	log.Println("Migrating test_results: points → percentage")

	// Add percentage column
	if _, err := db.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
		log.Printf("Warning: could not add percentage column: %v", err)
		return
	}

	// Load divisor map for each test registration via its test's running_number
	type migrationRow struct {
		resultID   int64
		points     sql.NullFloat64
		runNumber  int
		valid      bool // true if running_number is in 1-6 range
	}

	rows, err := db.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations regs ON regs.id = tr.test_registration_id
		JOIN tests t ON t.id = regs.test_id
		WHERE tr.points IS NOT NULL
	`)
	if err != nil {
		log.Printf("Warning: could not query for migration: %v", err)
		return
	}
	defer rows.Close()

	var migrationRows []migrationRow
	for rows.Next() {
		var mr migrationRow
		var points sql.NullFloat64
		var runNum int
		if err := rows.Scan(&mr.resultID, &points, &runNum); err != nil {
			continue
		}
		mr.points = points
		mr.runNumber = runNum
		mr.valid = true
		migrationRows = append(migrationRows, mr)
	}

	// Apply conversion
	for _, mr := range migrationRows {
		if !mr.points.Valid {
			continue
		}

		divisor := getDivisor(mr.runNumber)
		if divisor == 0 {
			log.Printf("Migration warning: test_result id=%d has points=%.1f on test #%d — unknown scale, leaving unconverted", mr.resultID, mr.points.Float64, mr.runNumber)
			continue
		}

		percentage := mr.points.Float64 / float64(divisor) * 100.0
		if percentage < 0 || percentage > 100 {
			log.Printf("Migration warning: test_result id=%d converted to %.2f%% (outside 0-100 range) — points were %.1f on test #%d (divisor %d)", mr.resultID, percentage, mr.points.Float64, mr.runNumber, divisor)
		}

		_, err := db.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, percentage, mr.resultID)
		if err != nil {
			log.Printf("Warning: could not update test_result id=%d: %v", mr.resultID, err)
		}
	}

	// Drop old points column
	if _, err := db.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		log.Printf("Warning: could not drop points column: %v", err)
	} else {
		log.Println("Migration complete: test_results points → percentage")
	}
}

// getDivisor returns the points scale divisor for a given test running number.
// Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30.
func getDivisor(runningNumber int) int {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return 0 // unknown — no divisor available
	}
}
