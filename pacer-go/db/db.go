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
	if err := runMigrations(database); err != nil {
		return nil, fmt.Errorf("run migrations: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// runMigrations applies incremental schema/data changes. Each migration is
// idempotent and safe to run on an already-migrated database.
func runMigrations(database *sql.DB) error {
	// Migration: Add score column (percentage 0-100) to test_results if missing.
	if err := addScoreColumn(database); err != nil {
		return fmt.Errorf("add score column: %w", err)
	}

	// Migration: Convert existing points values to percentage scores.
	if err := convertPointsToPercentages(database); err != nil {
		return fmt.Errorf("convert points to percentages: %w", err)
	}

	// Migration: Add identity columns to course_runs (semester, study_program,
	// course_level, assigned_instructor_id, status).
	if err := addCourseRunIdentityColumns(database); err != nil {
		return fmt.Errorf("add course run identity columns: %w", err)
	}

	return nil
}

// addScoreColumn adds the score REAL column if it does not already exist.
func addScoreColumn(database *sql.DB) error {
	// Check if score column already exists
	var count int
	err := database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'score'`).Scan(&count)
	if err != nil {
		return fmt.Errorf("check score column: %w", err)
	}
	if count > 0 {
		return nil // Already exists
	}

	_, err = database.Exec(`ALTER TABLE test_results ADD COLUMN score REAL DEFAULT NULL`)
	if err != nil {
		return fmt.Errorf("add score column: %w", err)
	}
	log.Println("Migration: added score column to test_results")
	return nil
}

// divisorForTestNumber returns the historical point scale for a given test number.
// Tests 1,2,4,5 were out of 60; tests 3,6 were out of 30.
// Returns 0 when the test number is not in the known range (1-6).
func divisorForTestNumber(n int) int {
	switch n {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return 0
	}
}

// convertPointsToPercentages converts existing points values to percentage scores.
// Only converts rows where points is non-NULL and score is NULL (already converted).
// Rows with unmapped test numbers or out-of-range results are logged as warnings.
func convertPointsToPercentages(database *sql.DB) error {
	// Find all registrations that have a result with points set but no score yet.
	rows, err := database.Query(`
		SELECT tr.id, res.id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL AND res.score IS NULL
	`)
	if err != nil {
		return fmt.Errorf("query for conversion: %w", err)
	}
	defer rows.Close()

	converted := 0
	warned := 0
	for rows.Next() {
		var regID, resID int64
		var points int
		var testNumber int
		if err := rows.Scan(&regID, &resID, &points, &testNumber); err != nil {
			log.Printf("Migration warning: error scanning row: %v", err)
			continue
		}

		divisor := divisorForTestNumber(testNumber)
		if divisor == 0 {
			log.Printf("Migration warning: result id=%d (registration %d, test #%d): unknown test number %d — skipping conversion", resID, regID, testNumber, testNumber)
			warned++
			continue
		}

		percentage := float64(points) / float64(divisor) * 100.0

		// Store the computed percentage; do not clamp — out-of-range values
		// indicate data quality problems that should be surfaced.
		if percentage < 0 || percentage > 100 {
			log.Printf("Migration warning: result id=%d (registration %d, test #%d): points=%d converts to %.2f%% — outside 0-100 range", resID, regID, testNumber, points, percentage)
			warned++
		}

		_, err := database.Exec(`UPDATE test_results SET score = ? WHERE id = ?`, percentage, resID)
		if err != nil {
			log.Printf("Migration warning: failed to update result %d: %v", resID, err)
			continue
		}
		converted++
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterate conversion rows: %w", err)
	}

	log.Printf("Migration: converted %d test results from points to percentages (%d warnings)", converted, warned)
	return nil
}

// addCourseRunIdentityColumns adds semester, study_program, course_level,
// assigned_instructor_id, and status columns to the course_runs table.
// Existing runs get their status derived from end_date (Completed if past, Active otherwise).
// Identity attributes are left NULL — they show "Needs review" until filled via the UI.
func addCourseRunIdentityColumns(database *sql.DB) error {
	cols := []string{"semester", "study_program", "course_level", "assigned_instructor_id", "status"}
	for _, col := range cols {
		var count int
		err := database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name = ?`, col).Scan(&count)
		if err != nil {
			return fmt.Errorf("check column %s: %w", col, err)
		}
		if count > 0 {
			continue // Already exists
		}

		switch col {
		case "semester":
			_, err = database.Exec(`ALTER TABLE course_runs ADD COLUMN semester TEXT DEFAULT NULL`)
			if err != nil {
				return fmt.Errorf("add semester column: %w", err)
			}
		case "study_program":
			_, err = database.Exec(`ALTER TABLE course_runs ADD COLUMN study_program TEXT DEFAULT NULL`)
			if err != nil {
				return fmt.Errorf("add study_program column: %w", err)
			}
		case "course_level":
			_, err = database.Exec(`ALTER TABLE course_runs ADD COLUMN course_level TEXT DEFAULT NULL`)
			if err != nil {
				return fmt.Errorf("add course_level column: %w", err)
			}
		case "assigned_instructor_id":
			_, err = database.Exec(`ALTER TABLE course_runs ADD COLUMN assigned_instructor_id INTEGER DEFAULT NULL REFERENCES users(id)`)
			if err != nil {
				return fmt.Errorf("add assigned_instructor_id column: %w", err)
			}
		case "status":
			// Add the column with a default of 'active' to avoid leaving it NULL on existing rows
			_, err = database.Exec(`ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'`)
			if err != nil {
				return fmt.Errorf("add status column: %w", err)
			}
			// Update existing rows: set status based on whether end_date has already passed
			_, err = database.Exec(`UPDATE course_runs SET status = 'completed' WHERE end_date < date('now')`)
			if err != nil {
				return fmt.Errorf("set initial status from end_date: %w", err)
			}
		}
		log.Printf("Migration: added column '%s' to course_runs", col)
	}
	return nil
}
