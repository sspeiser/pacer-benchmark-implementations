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

	// Run migration from points to percentage if needed
	if err := migratePointsToPercentage(database); err != nil {
		return nil, fmt.Errorf("migrate: %w", err)
	}

	// Add identity columns to course_runs if they don't exist
	if err := migrateCourseRunIdentity(database); err != nil {
		return nil, fmt.Errorf("migrate course run identity: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToPercentage converts the legacy "points" column in test_results
// to a "percentage" column (0-100) based on each test's running_number scale.
// This migration is idempotent — safe to run multiple times or against an already-migrated DB.
func migratePointsToPercentage(db *sql.DB) error {
	// Check if migration is needed: does the table have a "points" column?
	var hasPointsColumn int
	err := db.QueryRow(`
		SELECT COUNT(*) FROM pragma_table_info('test_results') 
		WHERE name = 'points'
	`).Scan(&hasPointsColumn)
	if err != nil {
		return fmt.Errorf("check table schema: %w", err)
	}

	// If no "points" column, migration already done or not needed
	if hasPointsColumn == 0 {
		return nil
	}

	log.Println("Migrating test_results.points → percentage...")

	// Start a transaction for atomicity
	xc, err := db.Begin()
	if err != nil {
		return fmt.Errorf("begin migration tx: %w", err)
	}
	defer xc.Rollback()

	// Create new table with percentage column
	newCreateSQL := `CREATE TABLE test_results_new (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
  attended INTEGER NOT NULL DEFAULT 0,
  percentage REAL,
  passed INTEGER,
  notes TEXT NOT NULL DEFAULT '',
  recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  recorded_by_id INTEGER NOT NULL REFERENCES users(id)
)`

	if _, err := xc.Exec(newCreateSQL); err != nil {
		return fmt.Errorf("create new table: %w", err)
	}

	// Copy data with conversion.
	// The divisor based on test running_number:
	// Tests 1, 2, 4, 5 → divisor 60
	// Tests 3, 6       → divisor 30
	// For tests outside 1-6 or with out-of-range results, store the raw converted value (no clamping)
	copySQL := `
		INSERT INTO test_results_new (
			id, test_registration_id, attended,
			percentage, passed, notes, recorded_at, recorded_by_id
		)
		SELECT 
			tr_old.id,
			tr_old.test_registration_id,
			tr_old.attended,
			CASE 
				WHEN tr_old.points IS NULL THEN NULL
				ELSE tr_old.points * 100.0 / (
					CASE t.running_number
						WHEN 3 THEN 30
						WHEN 6 THEN 30
						ELSE 60
					END
				)
			END,
			tr_old.passed,
			tr_old.notes,
			tr_old.recorded_at,
			tr_old.recorded_by_id
		FROM test_results tr_old
		JOIN test_registrations reg ON reg.id = tr_old.test_registration_id
		JOIN tests t ON t.id = reg.test_id
	`

	if _, err := xc.Exec(copySQL); err != nil {
		return fmt.Errorf("copy data with conversion: %w", err)
	}

	// Log rows that have unknown test numbers (outside 1-6) and out-of-range percentages
	var warningRows []string
	rows, err := xc.Query(`
		SELECT tr_old.id, reg.test_id, t.running_number, tr_old.points,
		       CASE 
				WHEN tr_old.points IS NULL THEN 'NULL'
				ELSE printf('%.2f', tr_old.points * 100.0 / (
					CASE t.running_number
						WHEN 3 THEN 30
						WHEN 6 THEN 30
						ELSE 60
					END
				))
			END as percentage_str
		FROM test_results tr_old
		JOIN test_registrations reg ON reg.id = tr_old.test_registration_id
		JOIN tests t ON t.id = reg.test_id
		WHERE t.running_number < 1 OR t.running_number > 6
	           OR (tr_old.points IS NOT NULL AND (
		               tr_old.points * 100.0 / (
		                   CASE t.running_number
		                       WHEN 3 THEN 30
		                       WHEN 6 THEN 30
		                       ELSE 60
		                   END
		               ) < 0 OR 
		               tr_old.points * 100.0 / (
		                   CASE t.running_number
		                       WHEN 3 THEN 30
		                       WHEN 6 THEN 30
		                       ELSE 60
		                   END
		               ) > 100
		           ))
	`)
	if err == nil {
		defer rows.Close()
		for rows.Next() {
			var trID, testID int64
			var runningNumber int
			var points sql.NullInt64
			var pctStr string
			rows.Scan(&trID, &testID, &runningNumber, &points, &pctStr)
			warningRows = append(warningRows,
				fmt.Sprintf("WARNING: test_result id=%d (test_id=%d, running_number=%d): points=%v → percentage=%s", 
					trID, testID, runningNumber, points, pctStr))
		}
	}

	for _, msg := range warningRows {
		log.Print(msg)
	}

	// Drop old table and rename new to original name
	if _, err := xc.Exec(`DROP TABLE test_results`); err != nil {
		return fmt.Errorf("drop old table: %w", err)
	}
	if _, err := xc.Exec(`ALTER TABLE test_results_new RENAME TO test_results`); err != nil {
		return fmt.Errorf("rename new table: %w", err)
	}

	// Recreate any indexes that existed on the old table (test_registration_id is covered by PRIMARY KEY/UNIQUE)
	// The schema has a UNIQUE constraint on test_registration_id embedded in the table def.

	if err := xc.Commit(); err != nil {
		return fmt.Errorf("commit migration: %w", err)
	}

	log.Println("Migration complete: points → percentage")
	return nil
}

// migrateCourseRunIdentity adds identity columns (semester, study_program, course_level, instructor_id, status)
// to the course_runs table. This migration is idempotent — safe to run multiple times or against an already-migrated DB.
func migrateCourseRunIdentity(db *sql.DB) error {
	// Check if migration is needed: does the table lack identity columns?
	var hasSemesterCol int
	err := db.QueryRow(`
		SELECT COUNT(*) FROM pragma_table_info('course_runs') 
		WHERE name = 'semester'
	`).Scan(&hasSemesterCol)
	if err != nil {
		return fmt.Errorf("check course_runs schema: %w", err)
	}

	// If semester column exists, migration already done
	if hasSemesterCol == 1 {
		return nil
	}

	log.Println("Migrating course_runs to add identity columns...")

	// Add new columns (idempotent with IF NOT EXISTS via ALTER TABLE)
	alterAdds := []string{
		`ALTER TABLE course_runs ADD COLUMN semester TEXT`,
		`ALTER TABLE course_runs ADD COLUMN study_program TEXT`,
		`ALTER TABLE course_runs ADD COLUMN course_level TEXT`,
		`ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)`,
		`ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'`,
	}

	for _, stmt := range alterAdds {
		if _, err := db.Exec(stmt); err != nil {
			// Column might already exist from partial run - just continue
			log.Printf("Note: %v (continuing)", err)
		}
	}

	// Set status based on end_date for existing runs
	// If end_date has passed, set to 'completed', otherwise 'active'
	_, err = db.Exec(`
		UPDATE course_runs 
		SET status = CASE 
			WHEN end_date < date('now') THEN 'completed' 
			ELSE 'active' 
		END 
		WHERE status IS NULL OR status == '' OR status == 'active'
	`)
	if err != nil {
		return fmt.Errorf("update course_runs status: %w", err)
	}

	log.Println("Migration complete: course_runs identity columns")
	return nil
}
