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

// getTestDivisor returns the original points scale divisor for a test's running_number.
// Tests 1, 2, 4, 5 were out of 60; tests 3 and 6 were out of 30.
func getTestDivisor(runningNumber int) (int, bool) {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60, true
	case 3, 6:
		return 30, true
	default:
		return 0, false
	}
}

// migrateTestResultsPercentage converts the old points-based test results to percentages.
// This runs on startup and is idempotent.
func migrateTestResultsPercentage(database *sql.DB) error {
	// Check if already migrated: iterate PRAGMA table_info looking for "percentage" column.
	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return fmt.Errorf("query PRAGMA: %w", err)
	}
	defer rows.Close()

	foundPercentage := false
	for rows.Next() {
		var cid, notnull, pk int
		var name, colType string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &colType, &notnull, &dflt, &pk); err != nil {
			continue
		}
		if name == "percentage" {
			foundPercentage = true
			break
		}
	}

	if foundPercentage {
		log.Println("Migration: test_results already uses percentage column (idempotent)")
		return nil // already migrated
	}

	log.Println("Migrating test_results: converting points → percentage")

	// Get all existing test results with their points and the associated test running_number.
	resultsRows, err := database.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations treg ON treg.id = tr.test_registration_id
		JOIN tests t ON t.id = treg.test_id
	`)
	if err != nil {
		return fmt.Errorf("query test_results for migration: %w", err)
	}
	defer resultsRows.Close()

	type pendingUpdate struct {
		ResultID    int64
		Percentage  float64
		TestNum     int
		HasDivisor  bool
		PointsValid bool
	}
	var updates []pendingUpdate

	for resultsRows.Next() {
		var id, runningNumber int
		var points sql.NullInt64
		if err := resultsRows.Scan(&id, &points, &runningNumber); err != nil {
			continue
		}
		divisor, ok := getTestDivisor(runningNumber)
		entry := pendingUpdate{
			ResultID:    int64(id),
			TestNum:     runningNumber,
			HasDivisor:  ok,
			PointsValid: points.Valid,
		}
		if points.Valid {
			if ok {
				pct := float64(points.Int64) / float64(divisor) * 100.0
				entry.Percentage = pct
				if pct < 0 || pct > 100 {
					log.Printf("WARNING: test result id=%d on test #%d converts to %.2f%% (out of 0-100 range, not clamped)",
						id, runningNumber, pct)
				}
			} else {
				// No known divisor — leave unconverted (NULL)
				log.Printf("WARNING: test result id=%d on test #%d has no known scale leaving unconverted",
					id, runningNumber)
			}
		}
		updates = append(updates, entry)
	}

	// Add the new percentage column if it doesn't exist.
	database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`)

	// Apply updates.
	for _, u := range updates {
		var pctFloat sql.NullFloat64
		if u.PointsValid && u.HasDivisor {
			pctFloat = sql.NullFloat64{Float64: u.Percentage, Valid: true}
		}
		_, err := database.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, pctFloat, u.ResultID)
		if err != nil {
			return fmt.Errorf("update result %d: %w", u.ResultID, err)
		}
	}

	// Drop old points column.
	_, err = database.Exec(`ALTER TABLE test_results DROP COLUMN points`)
	if err != nil {
		return fmt.Errorf("drop points column: %w", err)
	}

	log.Println("Migration complete: test_results converted to percentage")
	return nil
}

// migrateCourseRunIdentity adds identity-bearing columns to course_runs.
// This runs on startup and is idempotent.
func migrateCourseRunIdentity(database *sql.DB) error {
	// Check if already migrated: look for the 'semester' column.
	rows, err := database.Query(`PRAGMA table_info(course_runs)`)
	if err != nil {
		return fmt.Errorf("query PRAGMA course_runs: %w", err)
	}
	defer rows.Close()

	hasSemester := false
	for rows.Next() {
		var cid, notnull, pk int
		var name, colType string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &colType, &notnull, &dflt, &pk); err != nil {
			continue
		}
		if name == "semester" {
			hasSemester = true
			break
		}
	}

	if hasSemester {
		log.Println("Migration: course_runs already has identity columns (idempotent)")
		return nil // already migrated
	}

	log.Println("Migrating course_runs: adding identity columns")

	// Add columns one by one. SQLite ALTER TABLE ADD COLUMN is safe.
	type columnAdd struct {
		col  string
		typ  string
	
defl *string
	}
	cols := []columnAdd{
		{"semester", "TEXT DEFAULT NULL", nil},
		{"study_program", "TEXT DEFAULT NULL", nil},
		{"course_level", "TEXT DEFAULT NULL", nil},
		{"assigned_instructor_id", "INTEGER DEFAULT NULL REFERENCES users(id)", nil},
	}
	for _, c := range cols {
		// First check if this specific column already exists to be safe
		var count int
		checkSQL := fmt.Sprintf("SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name = '%s'", c.col)
		database.QueryRow(checkSQL).Scan(&count)
		if count == 0 {
			stmt := fmt.Sprintf("ALTER TABLE course_runs ADD COLUMN %s %s", c.col, c.typ)
			_, err := database.Exec(stmt)
			if err != nil {
				log.Printf("WARNING: adding column %s failed (may already exist): %v", c.col, err)
			}
		}
	}

	// Add the status column if missing.
	{
		var count int
		database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name = 'status'`).Scan(&count)
		if count == 0 {
			_, err := database.Exec(`ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'`)
			if err != nil {
				log.Printf("WARNING: adding column status failed (may already exist): %v", err)
			}
		}
	}

	// Set status based on existing run dates.
	// 'completed' if end_date has passed, 'active' otherwise.
	now := time.Now().Format("2006-01-02")
	_, err = database.Exec(`UPDATE course_runs SET status = CASE
		WHEN end_date < ? THEN 'completed'
		ELSE 'active'
	END WHERE status = 'active'`, now)
	if err != nil {
		return fmt.Errorf("set run status from dates: %w", err)
	}

	log.Println("Migration complete: course_runs identity columns added")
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

	// Run migration to convert old points → percentage
	if err := migrateTestResultsPercentage(database); err != nil {
		return nil, fmt.Errorf("run migration: %w", err)
	}

	// Run migration to add course run identity columns
	if err := migrateCourseRunIdentity(database); err != nil {
		return nil, fmt.Errorf("run migration: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}
