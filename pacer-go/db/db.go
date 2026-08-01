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

// divisorForRunningNumber returns the point-scale divisor for a test's sequence number.
// Tests 1, 2, 4, 5 are out of 60; tests 3, 6 are out of 30.
func divisorForRunningNumber(n int) (int, bool) {
	switch n {
	case 1, 2, 4, 5:
		return 60, true
	case 3, 6:
		return 30, true
	default:
		return 0, false
	}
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

	// Apply schema (CREATE TABLE IF NOT EXISTS — safe to run repeatedly)
	if _, err := database.Exec(schemaSQL); err != nil {
		return nil, fmt.Errorf("apply schema: %w", err)
	}

	// Run migrations
	if err := runMigrations(database); err != nil {
		return nil, fmt.Errorf("migrate: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// runMigrations applies incremental migrations. Each migration is idempotent.
func runMigrations(db *sql.DB) error {
	if err := migrateTestResultsPointsToScore(db); err != nil {
		return fmt.Errorf("migrate points→score: %w", err)
	}
	if err := migrateCourseRunIdentity(db); err != nil {
		return fmt.Errorf("migrate course_run identity: %w", err)
	}
	return nil
}

// migrateTestResultsPointsToScore converts the legacy integer "points" column
// to a REAL "score" column stored as 0–100 percentage. It is idempotent: if
// the "score" column already exists, it returns immediately; if the old
// "points" column does not exist, there is nothing to convert.
func migrateTestResultsPointsToScore(db *sql.DB) error {
	// 1. Check if the new "score" column already exists — migration may have run.
	var scoreExists int
	err := db.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'score'`).Scan(&scoreExists)
	if err != nil || scoreExists > 0 {
		return nil // Already migrated or schema already has score
	}

	// 2. Check if the old "points" column exists at all.
	var pointsExists int
	err = db.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'`).Scan(&pointsExists)
	if err != nil || pointsExists == 0 {
		return nil // No old column; nothing to do
	}

	log.Println("Migrating test_results.points → score (percentage)...")

	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	// 2a. Create new table with the desired schema.
	_, err = tx.Exec(`
		CREATE TABLE test_results_new (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
			attended INTEGER NOT NULL DEFAULT 0,
			score REAL,
			passed INTEGER,
			notes TEXT NOT NULL DEFAULT '',
			recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
			recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)`)
	if err != nil {
		return fmt.Errorf("create test_results_new: %w", err)
	}

	// 2b. Copy data with conversion. We need the test running_number for each result
	// to determine the divisor. Results whose test number has no known divisor (outside
	// 1-6) or that convert outside 0-100 are copied as-is (unconverted) and logged.
	rows, err := tx.Query(`
		SELECT tr.id, tr.test_registration_id, tr.attended, tr.points, tr.passed,
		       tr.notes, tr.recorded_at, tr.recorded_by_id,
		       t.running_number
		FROM test_results tr
		JOIN test_registrations tre ON tre.id = tr.test_registration_id
		JOIN tests t ON t.id = tre.test_id`)
	if err != nil {
		return fmt.Errorf("query old results: %w", err)
	}

	for rows.Next() {
		var id, regID int64
		var attended int
		var points sql.NullInt64
		var passed sql.NullInt64
		var notes, recordedAt string
		var recordedByID int64
		var runningNumber int

		if err := rows.Scan(&id, &regID, &attended, &points, &passed, &notes, &recordedAt, &recordedByID, &runningNumber); err != nil {
			rows.Close()
			return fmt.Errorf("scan result row: %w", err)
		}

		var scoreSql sql.NullFloat64
		if points.Valid && points.Int64 != 0 {
			divisor, ok := divisorForRunningNumber(runningNumber)
			if !ok {
				log.Printf("WARN: test_result id=%d references test running_number %d — no known scale, leaving unconverted (raw points=%d)", id, runningNumber, points.Int64)
				// Store as-is so the data isn't silently lost
				score := float64(points.Int64)
				scoreSql = sql.NullFloat64{Valid: true, Float64: score}
			} else {
				score := float64(points.Int64) / float64(divisor) * 100.0
				if score < 0 || score > 100 {
					log.Printf("WARN: test_result id=%d converts to %.2f%% (outside 0-100) — stored unclamped for review", id, score)
				}
				scoreSql = sql.NullFloat64{Valid: true, Float64: score}
			}
		} else if points.Valid && points.Int64 == 0 {
			// 0 points → 0% is a valid conversion
			s := 0.0
			scoreSql = sql.NullFloat64{Valid: true, Float64: s}
		}

		_, err := tx.Exec(`
			INSERT INTO test_results_new (id, test_registration_id, attended, score, passed, notes, recorded_at, recorded_by_id)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
			id, regID, attended, scoreSql, passed, notes, recordedAt, recordedByID)
		if err != nil {
			rows.Close()
			return fmt.Errorf("insert result row id=%d: %w", id, err)
		}
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterating results: %w", err)
	}

	// 2c. Swap tables. Temporarily disable FK checks for the drop/rename dance.
	_, err = tx.Exec(`PRAGMA foreign_keys = OFF`)
	if err != nil {
		return err
	}
	_, err = tx.Exec(`DROP TABLE test_results`)
	if err != nil {
		return fmt.Errorf("drop old table: %w", err)
	}
	_, err = tx.Exec(`ALTER TABLE test_results_new RENAME TO test_results`)
	if err != nil {
		return fmt.Errorf("rename new table: %w", err)
	}
	_, err = tx.Exec(`PRAGMA foreign_keys = ON`)
	if err != nil {
		return err
	}

	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration: %w", err)
	}

	log.Println("Migration complete: test_results.points → score (percentage)")
	return nil
}

// columnExists checks if a column exists in a table using pragma_table_info.
func columnExists(db *sql.DB, table, column string) bool {
	var count int
	err := db.QueryRow(`SELECT COUNT(*) FROM pragma_table_info(?) WHERE name = ?`, table, column).Scan(&count)
	return err == nil && count > 0
}

// migrateCourseRunIdentity adds identity-bearing columns to the course_runs table
// and sets initial status values. It is idempotent: running it a second time
// changes nothing observable.
func migrateCourseRunIdentity(db *sql.DB) error {
	// Add missing columns one by one (idempotent per column)
	cols := []struct {
		name, sql string
	}{
		{"semester", `ALTER TABLE course_runs ADD COLUMN semester TEXT NOT NULL DEFAULT ''`},
		{"study_program", `ALTER TABLE course_runs ADD COLUMN study_program TEXT NOT NULL DEFAULT ''`},
		{"course_level", `ALTER TABLE course_runs ADD COLUMN course_level TEXT NOT NULL DEFAULT ''`},
		{"instructor_id", `ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)`},
		{"status", `ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'`},
	}

	for _, col := range cols {
		if !columnExists(db, "course_runs", col.name) {
			if _, err := db.Exec(col.sql); err != nil {
				return fmt.Errorf("add column %s: %w", col.name, err)
			}
			log.Printf("Migration: added column course_runs.%s", col.name)
		}
	}

	// Set status for rows that still have the default 'active' but whose end_date
	// has already passed. This is a pure function of start/end dates.
	now := time.Now()
	berlin, _ := time.LoadLocation("Europe/Berlin")
	nowStr := now.In(berlin).Format("2006-01-02")

	result, err := db.Exec(`
		UPDATE course_runs SET status = 'completed'
		WHERE end_date < ? AND (status = 'active' OR status IS NULL)`, nowStr)
	if err != nil {
		return fmt.Errorf("update run statuses: %w", err)
	}
	rowsAffected, _ := result.RowsAffected()
	if rowsAffected > 0 {
		log.Printf("Migration: set %d course runs to completed status", rowsAffected)
	}

	return nil
}
