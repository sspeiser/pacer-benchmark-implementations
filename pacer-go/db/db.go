package db

import (
	"database/sql"
	_ "embed"
	"fmt"
	"log"
	"time"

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
	if err := migrateCourseRunStatus(database); err != nil {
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

// migrateCourseRunStatus sets status for existing course runs based on end date.
// Runs with end_date in the past get 'completed', others get 'active'.
// This is idempotent.
func migrateCourseRunStatus(database *sql.DB) error {
	// First, try to add the column if it doesn't exist (idempotent with IF NOT EXISTS in some DBs)
	// For SQLite, ALTER TABLE ADD COLUMN is idempotent - it just silently fails if column exists
	_, _ = database.Exec(`ALTER TABLE course_runs ADD COLUMN status TEXT DEFAULT 'active'`)

	// Now check if there are any runs that still have default/empty status
	// Since the schema adds DEFAULT 'active', all pre-existing rows would have 'active'
	// We need to check if this is the first run - if there's only one run and it's active,
	// we might need to set it based on end date
	// Actually, a simpler approach: just set all runs that don't have a non-default status
	// based on their end dates. Since we can't easily detect "just added", we'll check:
	// If a run has end_date in past but status is 'active' (the default), change it to 'completed'

	rows, err := database.Query(`SELECT id, end_date FROM course_runs`)
	if err != nil {
		// If this still fails, schema might not be initialized yet
		return nil
	}
	defer rows.Close()

	var updates []struct {
		id           int64
		newStatus    string
		endDateStr   string
	}

	for rows.Next() {
		var id int64
		var endDateStr string
		if err := rows.Scan(&id, &endDateStr); err != nil {
			continue
		}

		newStatus := "active"
		if endDateStr != "" {
			endDate, err := time.Parse("2006-01-02", endDateStr)
			if err == nil {
				// Check if end date is in the past
				if endDate.Before(time.Now()) {
					newStatus = "completed"
				}
			}
		}
		updates = append(updates, struct {
			id         int64
			newStatus  string
			endDateStr string
		}{id, newStatus, endDateStr})
	}

	// Now update the runs with the determined status
	for _, u := range updates {
		// Set status based on end date
		_, err := database.Exec(`UPDATE course_runs SET status = ? WHERE id = ?`, u.newStatus, u.id)
		if err != nil {
			log.Printf("Error updating course run %d: %v", u.id, err)
		}
	}

	return nil
}
