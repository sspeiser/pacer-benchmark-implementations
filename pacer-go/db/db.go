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

	database.SetMaxOpenConns(10)

	// Ensure percentage column exists (for schema evolution)
	if _, err := database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
		// Column might already exist, which is fine
		_ = err
	}

	// Run migrations
	if err := migratePointsToPercentage(database); err != nil {
		return nil, fmt.Errorf("migration: %w", err)
	}
	if err := migrateCourseRunsIdentity(database); err != nil {
		return nil, fmt.Errorf("migration: %w", err)
	}

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToPercentage converts existing test results from points to percentage.
// This is idempotent and safe to run multiple times.
func migratePointsToPercentage(database *sql.DB) error {
	// Find all test results that have points but no percentage yet
	rows, err := database.Query(`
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

	type resultToMigrate struct {
		id            int64
		points        int64
		testNumber    int
	}

	var toMigrate []resultToMigrate
	for rows.Next() {
		var r resultToMigrate
		if err := rows.Scan(&r.id, &r.points, &r.testNumber); err != nil {
			continue
		}
		toMigrate = append(toMigrate, r)
	}

	// Process each result
	for _, r := range toMigrate {
		divisor := getDivisorForTestNumber(r.testNumber)
		if divisor == 0 {
			// Test number outside 1-6, log warning and skip
			log.Printf("Warning: Test result ID %d has test number %d (outside 1-6), skipping conversion", r.id, r.testNumber)
			continue
		}

		percentage := float64(r.points) / float64(divisor) * 100.0

		// If percentage is outside 0-100, log warning but still store it
		if percentage < 0 || percentage > 100 {
			log.Printf("Warning: Test result ID %d converts to %.2f%% (outside 0-100), storing anyway", r.id, percentage)
		}

		_, err := database.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, percentage, r.id)
		if err != nil {
			log.Printf("Error updating result ID %d: %v", r.id, err)
		}
	}

	return nil
}

// getDivisorForTestNumber returns the divisor for a test based on its running number.
// Returns 0 for test numbers outside 1-6.
func getDivisorForTestNumber(testNumber int) int {
	switch testNumber {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return 0
	}
}

// migrateCourseRunsIdentity adds identity attributes to course runs.
// Sets status based on end_date, leaves identity attributes as NULL.
// This is idempotent: if a run already has a status set, it's left alone.
func migrateCourseRunsIdentity(database *sql.DB) error {
	// Add columns if they don't exist
	for _, col := range []string{
		"ALTER TABLE course_runs ADD COLUMN semester TEXT",
		"ALTER TABLE course_runs ADD COLUMN study_program TEXT",
		"ALTER TABLE course_runs ADD COLUMN course_level TEXT",
		"ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id) ON DELETE SET NULL",
		"ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'",
	} {
		_, _ = database.Exec(col) // Ignore errors if columns already exist
	}

	// Set status based on end_date for runs that haven't been migrated yet
	// A run is considered "completed" if its end_date is in the past
	_, err := database.Exec(`
		UPDATE course_runs
		SET status = 'completed'
		WHERE status = 'active' AND end_date < datetime('now', 'localtime')
	`)
	if err != nil {
		return err
	}

	return nil
}
