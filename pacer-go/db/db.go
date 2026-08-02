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

//go:embed migrate_points_to_score.sql
var migrationSQL string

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

	DB = database

	// Run data migrations
	if err := migratePointsToScore(database); err != nil {
		log.Printf("WARNING: migration points→score failed: %v", err)
	}

	if err := migrateCourseRunIdentity(database); err != nil {
		log.Printf("WARNING: migration course_run_identity failed: %v", err)
	}

	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToScore converts the legacy integer "points" column in test_results
// to a floating-point "score" column stored as a percentage (0-100).
// The conversion uses the test's running_number to determine the divisor:
//   - Tests 1, 2, 4, 5 → divisor 60
//   - Tests 3, 6        → divisor 30
// Results with null points stay null. Results whose test number is outside 1-6
// are left unconverted (null score) and logged as a warning.
func migratePointsToScore(db *sql.DB) error {
	// Check if the old "points" column exists
	var count int
	err := db.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'`).Scan(&count)
	if err != nil {
		return fmt.Errorf("check columns: %w", err)
	}
	if count == 0 {
		// No "points" column — either fresh database or already migrated. Nothing to do.
		return nil
	}

	log.Println("Migrating test_results: points → score (percentage)")

	// Log rows that will be affected for review
	rows, err := db.Query(`
		SELECT tr.id, t.running_number, tr.points
		FROM test_results tr
		JOIN test_registrations reg ON reg.id = tr.test_registration_id
		JOIN tests t ON t.id = reg.test_id
	`)
	if err == nil {
		defer rows.Close()
		for rows.Next() {
			var id, points sql.NullInt64
			var runningNumber int
			if err := rows.Scan(&id, &runningNumber, &points); err != nil {
				continue
			}
			divisor := getDivisor(runningNumber)
			if divisor > 0 && points.Valid {
				pct := float64(points.Int64) / float64(divisor) * 100.0
				log.Printf("  test_result id=%d, test#%d: %d/%d → %.2f%%", id.Int64, runningNumber, points.Int64, divisor, pct)
			} else if divisor == 0 {
				log.Printf("WARNING: test_result id=%d references test#%d with no known scale; leaving unconverted (null)", id.Int64, runningNumber)
			} else if !points.Valid {
				log.Printf("  test_result id=%d: null points → null score", id.Int64)
			}
		}
	}

	// Execute the migration as a single transaction
	tx, err := db.Begin()
	if err != nil {
		return fmt.Errorf("begin migration tx: %w", err)
	}
	defer tx.Rollback()

	_, err = tx.Exec(migrationSQL)
	if err != nil {
		return fmt.Errorf("execute migration SQL: %w", err)
	}

	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration tx: %w", err)
	}

	log.Println("Migration points → score complete")
	return nil
}

// getDivisor returns the point-maximum for a given test running_number.
// Returns 0 if the test number has no known scale.
func getDivisor(runningNumber int) int {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return 0
	}
}

// migrateCourseRunIdentity adds identity-bearing columns to the course_runs table:
// semester, study_program, course_level, instructor_id, and status.
// For pre-existing runs: sets status to 'completed' if end_date is in the past, else 'active'.
// Leaves the four identity attributes NULL (Needs review).
// Idempotent: checks for column existence before altering.
func migrateCourseRunIdentity(db *sql.DB) error {
	cols := []struct {
		name    string
		sqlType string
	}{
		{"semester", "TEXT DEFAULT NULL"},
		{"study_program", "TEXT DEFAULT NULL"},
		{"course_level", "TEXT DEFAULT NULL"},
		{"instructor_id", "INTEGER DEFAULT NULL REFERENCES users(id)"},
	}

	for _, col := range cols {
		var count int
		err := db.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name = ?`, col.name).Scan(&count)
		if err != nil {
			return fmt.Errorf("check column %s: %w", col.name, err)
		}
		if count > 0 {
			continue // column already exists
		}
		_, err = db.Exec(fmt.Sprintf(`ALTER TABLE course_runs ADD COLUMN %s %s`, col.name, col.sqlType))
		if err != nil {
			return fmt.Errorf("add column %s: %w", col.name, err)
		}
		log.Printf("  Added column course_runs.%s", col.name)
	}

	// Check if status column exists
	var statusCount int
	err := db.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name = 'status'`).Scan(&statusCount)
	if err != nil {
		return fmt.Errorf("check column status: %w", err)
	}
	if statusCount == 0 {
		_, err = db.Exec(`ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'`)
		if err != nil {
			return fmt.Errorf("add column status: %w", err)
		}
		log.Printf("  Added column course_runs.status")
	}

	// Set status for existing runs: completed if end_date < now, active otherwise.
	berlin, _ := time.LoadLocation("Europe/Berlin")
	now := time.Now().In(berlin)

	rows, err := db.Query(`SELECT id, end_date FROM course_runs`)
	if err != nil {
		return fmt.Errorf("query course_runs: %w", err)
	}
	defer rows.Close()

	for rows.Next() {
		var id int64
		var endDate string
		if err := rows.Scan(&id, &endDate); err != nil {
			continue
		}
		endDateParsed, err := time.ParseInLocation("2006-01-02", endDate, berlin)
		if err != nil {
			continue // skip malformed dates
		}
		status := "active"
		if !now.After(endDateParsed.AddDate(0, 0, 1)) {
			// The run ends on end_date (inclusive). If now is before the day after end_date, it's still active.
			status = "active"
		} else {
			status = "completed"
		}
		_, err = db.Exec(`UPDATE course_runs SET status = ? WHERE id = ? AND status = 'active'`, status, id)
		if err != nil {
			log.Printf("  WARNING: failed to update run %d status: %v", id, err)
		}
	}

	log.Println("Migration course_run_identity complete")
	return nil
}
