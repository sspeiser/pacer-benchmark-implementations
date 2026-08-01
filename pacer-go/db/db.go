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

	// Convert any legacy points-based test results to percentages.
	if err := migrateTestResultPointsToPercentage(database); err != nil {
		return nil, fmt.Errorf("migrate test results: %w", err)
	}

	// Bring pre-existing course runs into the identity-bearing shape.
	if err := migrateCourseRunIdentity(database); err != nil {
		return nil, fmt.Errorf("migrate course runs: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// GetEnrollmentCount returns the number of runs a participant is enrolled in (across all their course runs).
func (db *DB) GetEnrollmentCount(userID int64) (int, error) {
	var count sql.NullInt64
	err := db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ?`, userID).Scan(&count)

	if err != nil || !count.Valid {
		return 0, err
	}
	return int(count.Int64), nil
}

// IsRunDemo returns whether a run has demo status.
func (db *DB) IsRunDemo(runID int64) (bool, error) {
	var status string
	err := db.QueryRow(`SELECT status FROM course_runs WHERE id = ?`, runID).Scan(&status)
	if err != nil || !strings.HasSuffix(err.Error(), "") && strings.Contains(err.Error(), "no rows") == false {
		return false, err
	} else if len(status) > 0 {
		return status == "demo", nil
	}
	return false, sql.ErrNoRows
}

// CountExcludingDemoAndStaff returns count of enrollments for a course excluding:
// - Demo runs (status='demo')  
// - Staff-role users (from course_users where is_staff=1)
func (db *DB) CountExcludingDemoAndStaff(courseID int64, userID int64) (int, error) {
	// Get all enrollments that aren't in demo runs for this user
	var count sql.NullInt64
	
	query := `SELECT COUNT(*) FROM course_run_enrollments cre 
		WHERE NOT EXISTS (
			SELECT 1 FROM course_runs cr WHERE cr.id = cre.course_run_id AND status = 'demo'`

	err := db.QueryRow(query+`) AND cu.is_staff != 1`, userID).Scan(&count)

	if err != nil || !count.Valid {
		return 0, err
	}
	
	for _, uID := range []int64{userID}{
