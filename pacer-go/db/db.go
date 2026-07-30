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

// MigrateTestResultsToPercentage converts old integer points to percentage scores.
func MigrateTestResultsToPercentage(db *sql.DB) error {
	// 1. Check if 'score' column exists
	var colName string
	err := db.QueryRow(`
		SELECT name FROM pragma_table_info('test_results') WHERE name = 'score'
	`).Scan(&colName)

	if err == nil {
		log.Printf("Migration: 'score' column already exists, skipping conversion.")
		return nil
	}

	log.Println("Migrating test results to percentage scores...")

	// 2. Rename points to old_points and add score column
	// We use a transaction for safety
	tx, err := db.Begin()
	if err != nil {
		return fmt.Errorf("begin tx: %w", err)
	}
	defer tx.Rollback()

	_, err = tx.Exec(`ALTER TABLE test_results RENAME COLUMN points TO old_points`)
	if err != nil {
		// It might already be renamed if a previous migration failed halfway
		// Check if 'old_points' exists instead
		var colOld string
		errOld := tx.QueryRow(`SELECT name FROM pragma_table_info('test_results') WHERE name = 'old_points'`).Scan(&colOld)
		if errOld != nil {
			return fmt.Errorf("rename points to old_points: %w", err)
		}
	}

	_, err = tx.Exec(`ALTER TABLE test_results ADD COLUMN score REAL`)
	if err != nil {
		// Might already exist? If so, we just continue.
		// But the first check for 'score' should have caught this.
		return fmt.Errorf("add score column: %w", err)
	}

	// 3. Convert data
	rows, err := tx.Query(`
		SELECT tr.id, t.running_number, tr.old_points
		FROM test_results tr
		JOIN test_registrations reg ON tr.test_registration_id = reg.id
		JOIN tests t ON reg.test_id = t.id
	`)
	if err != nil {
		return fmt.Errorf("query for migration: %w", err)
	}
	defer rows.Close()

	for rows.Next() {
		var id int64
		var runNum int
		var oldPoints sql.NullInt64
		if err := rows.Scan(&id, &runNum, &oldPoints); err != nil {
			return fmt.Errorf("scan migration row: %w", err)
		}

		if !oldPoints.Valid {
			continue
		}

		var divisor int
		switch runNum {
		case 1, 2, 4, 5:
			divisor = 60
		case 3, 6:
			divisor = 30
		default:
			log.Printf("WARNING: Test result ID %d is for test number %d which has no known scale. Leaving unconverted.", id, runNum)
			// Leave it as null in score column? Or copy old_points?
			// Spec says "leaves it unconverted". In the new schema, 'score' is where we look.
			// If we leave it unconverted and store it in 'score', it might be misinterpreted.
			// But Requirement 4 says: "surfaces it clearly... for review by hand".
			// I'll just skip updating the 'score' column for this row.
			continue
		}

		percentage := float64(oldPoints.Int64) / float64(divisor) * 100.0

		if percentage < 0 || percentage > 100 {
			log.Printf("WARNING: Test result ID %d converted to %f%%, which is outside 0-100 range. Possible data quality issue.", id, percentage)
		}

		_, err = tx.Exec(`UPDATE test_results SET score = ? WHERE id = ?`, percentage, id)
		if err != nil {
			return fmt.Errorf("update score for ID %d: %w", id, err)
		}
	}

	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration tx: %w", err)
	}

	log.Println("Migration to percentage scores completed successfully.")
	return nil
}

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

	// Run migrations
	if err := MigrateTestResultsToPercentage(database); err != nil {
		log.Printf("migration error: %v", err)
		// We log but don't fail startup to avoid locking out the app if migration has a minor issue
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}
