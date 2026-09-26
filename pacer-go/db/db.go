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

	// Run migrations
	if err := migrate(database); err != nil {
		return nil, fmt.Errorf("migrate: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migrate handles database migrations.
func migrate(db *sql.DB) error {
	// Check if old schema exists (has 'points' column instead of 'score')
	var hasPoints int
	err := db.QueryRow("SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'").Scan(&hasPoints)
	if err != nil {
		return fmt.Errorf("check test_results columns: %w", err)
	}

	var hasScoreCol int
	err = db.QueryRow("SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'score'").Scan(&hasScoreCol)
	if err != nil {
		return fmt.Errorf("check test_results columns: %w", err)
	}

	// If table already has 'score' column, migration is done (idempotent)
	if hasScoreCol > 0 {
		log.Println("Migration: score column already exists, skipping")
	} else if hasPoints > 0 {
		log.Println("Migration: converting points to percentages...")
		if err := migratePointsToScore(db); err != nil {
			return err
		}
	}

	// Migrate course_runs to add identity attributes
	return migrateCourseRunIdentity(db)
}

// divisorForTest returns the divisor for a test based on its running_number.
// Returns 0 if no known divisor (test number outside 1-6).
func divisorForTest(runningNumber int) float64 {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return 0 // unknown test number
	}
}

func migratePointsToScore(db *sql.DB) error {
	// Step 1: Add score column if it doesn't exist
	_, err := db.Exec("ALTER TABLE test_results ADD COLUMN score REAL")
	if err != nil {
		// Column might already exist in a concurrent run
		return fmt.Errorf("add score column: %w", err)
	}

	// Step 2: Get all results with non-null points and their test's running_number
	rows, err := db.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations reg ON reg.id = tr.test_registration_id
		JOIN tests t ON t.id = reg.test_id
		WHERE tr.points IS NOT NULL`)
	if err != nil {
		return fmt.Errorf("query test_results: %w", err)
	}
	defer rows.Close()

	var affected, skipped int
	for rows.Next() {
		var id int64
		var points sql.NullInt64
		var runningNumber int
		if err := rows.Scan(&id, &points, &runningNumber); err != nil {
			continue
		}

		if !points.Valid {
			continue // skip nulls
		}

		d := divisorForTest(runningNumber)
		if d == 0 {
			log.Printf("Migration warning: result id=%d has test running_number=%d with no known divisor, skipped", id, runningNumber)
			skipped++
			continue
		}

		percentage := float64(points.Int64) / d * 100.0

		// Check for data quality issues: score outside 0-100
		if percentage < 0 || percentage > 100 {
			log.Printf("Migration warning: result id=%d converted to %.2f%% (outside 0-100 range), stored as-is", id, percentage)
		}

		// Store the percentage
		_, err := db.Exec("UPDATE test_results SET score = ? WHERE id = ?", percentage, id)
		if err != nil {
			return fmt.Errorf("update result %d: %w", id, err)
		}
		affected++
	}

	log.Printf("Migration complete: %d results converted, %d skipped (unknown divisor)", affected, skipped)
	return nil
}

// migrateCourseRunIdentity adds identity attributes to course_runs and sets status.
// This migration is idempotent — running it a second time changes nothing observable.
func migrateCourseRunIdentity(db *sql.DB) error {
	// Check if migration has already been applied (check for 'semester' column)
	var hasSemester int
	err := db.QueryRow("SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name = 'semester'").Scan(&hasSemester)
	if err != nil {
		return fmt.Errorf("check course_runs columns: %w", err)
	}

	if hasSemester > 0 {
		log.Println("Migration: course_run identity attributes already exist, skipping")
		// Even if columns exist, ensure status column has defaults for any NULL status
		var hasStatus int
		db.QueryRow("SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name = 'status'").Scan(&hasStatus)
		if hasStatus > 0 {
			return nil
		}
		return addOnlyStatusColumn(db)
	}

	// Add semester column
	_, err = db.Exec("ALTER TABLE course_runs ADD COLUMN semester TEXT")
	if err != nil {
		log.Printf("warning: adding semester column failed (may already exist): %v", err)
	}

	// Add study_program column
	_, err = db.Exec("ALTER TABLE course_runs ADD COLUMN study_program TEXT")
	if err != nil {
		log.Printf("warning: adding study_program column failed (may already exist): %v", err)
	}

	// Add course_level column
	_, err = db.Exec("ALTER TABLE course_runs ADD COLUMN course_level TEXT")
	if err != nil {
		log.Printf("warning: adding course_level column failed (may already exist): %v", err)
	}

	// Add instructor_id column
	_, err = db.Exec("ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)")
	if err != nil {
		log.Printf("warning: adding instructor_id column failed (may already exist): %v", err)
	}

	// Add status column with default 'active'
	_, err = db.Exec("ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")
	if err != nil {
		log.Printf("warning: adding status column failed (may already exist): %v", err)
		return nil // If we got this far, migration was partially applied
	}

	// Set status based on end_date: completed if end_date < now, else active
	_, err = db.Exec(`
		UPDATE course_runs 
		SET status = CASE 
			WHEN end_date < date('now') THEN 'completed'
			ELSE 'active'
		END
		WHERE status = 'active'`)
	if err != nil {
		return fmt.Errorf("update course_run statuses: %w", err)
	}

	log.Println("Migration: course_run identity attributes added successfully")
	return nil
}

func addOnlyStatusColumn(db *sql.DB) error {
	_, err := db.Exec("ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")
	if err != nil {
		log.Printf("warning: adding status column failed (may already exist): %v", err)
		return nil
	}

	// Set status based on end_date for any runs that still have default status
	_, err = db.Exec(`
		UPDATE course_runs 
		SET status = CASE 
			WHEN end_date < date('now') THEN 'completed'
			ELSE 'active'
		END
		WHERE status = 'active'`)
	if err != nil {
		return fmt.Errorf("update course_run statuses: %w", err)
	}

	log.Println("Migration: status column added to course_runs")
	return nil
}
