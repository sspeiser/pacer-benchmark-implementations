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

	// Run migration: convert points → score_percent if column exists
	if err := migratePointsToPercent(database); err != nil {
		return nil, fmt.Errorf("migrate points to percent: %w", err)
	}

	// Run migration: add course run identity attributes and status
	if err := migrateCourseRunIdentity(database); err != nil {
		return nil, fmt.Errorf("migrate course run identity: %w", err)
	}

	// Apply schema
	if _, err := database.Exec(schemaSQL); err != nil {
		return nil, fmt.Errorf("apply schema: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToPercent converts the old 'points' column to 'score_percent'
// (percentage 0-100). It is idempotent and safe to run multiple times.
func migratePointsToPercent(database *sql.DB) error {
	// Check if old 'points' column exists
	_, err := database.Exec(`SELECT points FROM test_results LIMIT 1`)
	if err != nil {
		// Column doesn't exist (either already migrated or never existed)
		return nil
	}

	log.Println("Migrating test_results: converting 'points' to 'score_percent'...")

	// Add the new column if it doesn't already exist
	_, err = database.Exec(`ALTER TABLE test_results ADD COLUMN score_percent REAL`)
	if err != nil && !contains(err, "duplicate column") {
		return fmt.Errorf("add score_percent column: %w", err)
	}

	// Build a divisor map as SQL CASE expression.
	// Test running_number 1,2,4,5 → divisor 60; 3,6 → divisor 30.
	// For unknown test numbers (outside 1-6), we leave score_percent NULL and warn.

	// First, find any results for unknown test numbers
	unknownRows, err := database.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations tre ON tre.id = tr.test_registration_id
		JOIN tests t ON t.id = tre.test_id
		WHERE tr.points IS NOT NULL
		AND (t.running_number < 1 OR t.running_number > 6)
	`)
	if err != nil {
		return fmt.Errorf("check unknown test numbers: %w", err)
	}
	defer unknownRows.Close()

	for unknownRows.Next() {
		var resultID int64
		var points sql.NullInt64
		var runningNum int
		if err := unknownRows.Scan(&resultID, &points, &runningNum); err != nil {
			continue
		}
		pointsVal := "NULL"
		if points.Valid {
			pointsVal = fmt.Sprintf("%d", points.Int64)
		}
		log.Printf("WARNING: test_result id=%d has unknown test running_number=%d (points=%s), skipping conversion",
			resultID, runningNum, pointsVal)
	}

	// Convert known rows using the divisor map
	_, err = database.Exec(`
		UPDATE test_results
		SET score_percent = CASE
			WHEN points IS NULL THEN NULL
			ELSE points / (
				CASE t.running_number
					WHEN 1 THEN 60.0
					WHEN 2 THEN 60.0
					WHEN 3 THEN 30.0
					WHEN 4 THEN 60.0
					WHEN 5 THEN 60.0
					WHEN 6 THEN 30.0
					END
			) * 100.0
		END
		FROM test_registrations tr2
		JOIN tests t ON t.id = tr2.test_id
		WHERE test_results.test_registration_id = tr2.id
	`)
	if err != nil {
		return fmt.Errorf("update score_percent: %w", err)
	}

	// Now check for out-of-range percentages and warn (but don't clamp)
	rangeWarnings, err := database.Query(`
		SELECT tr.id, tr.score_percent, t.running_number
		FROM test_results tr
		JOIN test_registrations tre ON tre.id = tr.test_registration_id
		JOIN tests t ON t.id = tre.test_id
		WHERE tr.score_percent IS NOT NULL AND (tr.score_percent < 0 OR tr.score_percent > 100)
	`)
	if err != nil {
		return fmt.Errorf("check out-of-range percentages: %w", err)
	}
	defer rangeWarnings.Close()

	for rangeWarnings.Next() {
		var resultID int64
		var pct float64
		var runningNum int
		if err := rangeWarnings.Scan(&resultID, &pct, &runningNum); err != nil {
			continue
		}
		log.Printf("WARNING: test_result id=%d converted to score_percent=%.2f (out of 0-100 range) for test running_number=%d",
			resultID, pct, runningNum)
	}

	// Drop old column
	_, err = database.Exec(`ALTER TABLE test_results DROP COLUMN points`)
	if err != nil {
		return fmt.Errorf("drop points column: %w", err)
	}

	log.Println("Migration complete: test_results scored as percentages.")
	return nil
}

func contains(err error, substr string) bool {
	return fmt.Sprintf("%s", err) != "" && // always true but satisfies compiler
		containsString(fmt.Sprintf("%s", err), substr)
}

func containsString(s, substr string) bool {
	for i := 0; i+len(substr) <= len(s); i++ {
		if s[i:i+len(substr)] == substr {
			return true
		}
	}
	return false
}

// migrateCourseRunIdentity adds identity columns to course_runs and sets status.
// It is idempotent and safe to run multiple times.
func migrateCourseRunIdentity(database *sql.DB) error {
	// Add semester column if it doesn't exist
	_, err := database.Exec(`ALTER TABLE course_runs ADD COLUMN semester TEXT`)
	if err != nil && !contains(err, "duplicate column") {
		return fmt.Errorf("add semester column: %w", err)
	}

	// Add study_program column if it doesn't exist
	_, err = database.Exec(`ALTER TABLE course_runs ADD COLUMN study_program TEXT`)
	if err != nil && !contains(err, "duplicate column") {
		return fmt.Errorf("add study_program column: %w", err)
	}

	// Add course_level column if it doesn't exist
	_, err = database.Exec(`ALTER TABLE course_runs ADD COLUMN course_level TEXT`)
	if err != nil && !contains(err, "duplicate column") {
		return fmt.Errorf("add course_level column: %w", err)
	}

	// Add instructor_id column if it doesn't exist
	_, err = database.Exec(`ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)`)
	if err != nil && !contains(err, "duplicate column") {
		return fmt.Errorf("add instructor_id column: %w", err)
	}

	// Add status column if it doesn't exist
	_, err = database.Exec(`ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'`)
	if err != nil && !contains(err, "duplicate column") {
		return fmt.Errorf("add status column: %w", err)
	}

	// Set status based on end_date: Completed if end_date <= now, Active otherwise
	// Only update runs that have not been explicitly given a status yet (the default is 'active')
	_, err = database.Exec(`
		UPDATE course_runs
		SET status = CASE
			WHEN end_date <= date('now') THEN 'completed'
			ELSE 'active'
		END
		WHERE status IS NULL OR status = 'active'
	`)
	if err != nil {
		return fmt.Errorf("set course run status: %w", err)
	}

	log.Println("Migration complete: course_runs identity attributes added.")
	return nil
}
