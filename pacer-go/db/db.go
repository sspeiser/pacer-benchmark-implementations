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

// divisorForTestNumber returns the point-scale divisor for a given test number.
// Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30.
// Returns 0 when the test number is outside the known range 1-6.
func divisorForTestNumber(num int) float64 {
	switch num {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return 0 // unknown — do not guess
	}
}

// migratePointsToScoreLegacy converts the old points INTEGER column to score REAL.
// This runs against a database that still has the pre-migration schema.
func migratePointsToScoreLegacy(database *sql.DB) error {
	// Verify the table has the 'points' column (not yet migrated)
	var colName sql.NullString
	err := database.QueryRow(`
		SELECT name FROM pragma_table_info('test_results') WHERE name = 'points'
	`).Scan(&colName)
	if err != nil || !colName.Valid {
		// No points column — table may be new (empty DB) or already migrated.
		return nil
	}

	log.Println("Migration: converting test_results.points → score REAL")

	// Collect all test results with their test running numbers
	rows, err := database.Query(`
		SELECT tr.id, tr.test_registration_id, tr.attended, tr.points, tr.passed,
		       tr.notes, tr.recorded_at, tr.recorded_by_id,
		       t.running_number
		FROM test_results tr
		JOIN test_registrations trg ON trg.id = tr.test_registration_id
		JOIN tests t ON t.id = trg.test_id
		ORDER BY tr.id`)
	if err != nil {
		return fmt.Errorf("query test_results for migration: %w", err)
	}
	defer rows.Close()

	type resultRow struct {
		id               int64
		regID            int64
		attended         bool
		points           *int
		passed           *bool
		notes            string
		recordedAt       string
		recordedByID     int64
		testRunningNumber int
	}

	var results []resultRow
	for rows.Next() {
		var r resultRow
		var p sql.NullInt64
		var passed sql.NullInt64
		var notes sql.NullString
		var recordedAt sql.NullString
		if err := rows.Scan(&r.id, &r.regID, &r.attended, &p, &passed,
			&notes, &recordedAt, &r.recordedByID, &r.testRunningNumber); err != nil {
			return fmt.Errorf("scan migration row: %w", err)
		}
		if p.Valid {
			v := int(p.Int64)
			r.points = &v
		}
		if passed.Valid {
			v := passed.Int64 == 1
			r.passed = &v
		}
		if notes.Valid {
			r.notes = notes.String
		} else {
			r.notes = ""
		}
		if recordedAt.Valid {
			r.recordedAt = recordedAt.String
		} else {
			r.recordedAt = "CURRENT_TIMESTAMP"
		}
		results = append(results, r)
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("iteration error during migration: %w", err)
	}

	if len(results) == 0 {
		log.Println("Migration: no test results to convert")
		return nil
	}

	// Build new table
	_, err = database.Exec(`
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

	// Insert converted rows
	tx, err := database.Begin()
	if err != nil {
		return fmt.Errorf("begin migration tx: %w", err)
	}

	stmt, err := tx.Prepare(`
		INSERT INTO test_results_new (id, test_registration_id, attended, score, passed, notes, recorded_at, recorded_by_id)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?)`)
	if err != nil {
		tx.Rollback()
		return fmt.Errorf("prepare insert: %w", err)
	}
	defer stmt.Close()

	for _, r := range results {
		var score *float64
		if r.points != nil {
			divisor := divisorForTestNumber(r.testRunningNumber)
			if divisor == 0 {
				// Unknown test number — leave unconverted
				log.Printf("Migration: WARNING test_result id=%d on test #%d has no known scale — left unconverted",
					r.id, r.testRunningNumber)
				score = nil
			} else {
				percentage := float64(*r.points) / divisor * 100
				s := percentage
				score = &s
				if percentage < 0 || percentage > 100 {
					log.Printf("Migration: WARNING test_result id=%d on test #%d converts to %.2f%% (outside 0-100) — stored without clamping",
						r.id, r.testRunningNumber, percentage)
				}
			}
		}

		attendedInt := 0
		if r.attended {
			attendedInt = 1
		}

		_, err := stmt.Exec(r.id, r.regID, attendedInt, score, r.passed, r.notes, r.recordedAt, r.recordedByID)
		if err != nil {
			tx.Rollback()
			return fmt.Errorf("insert row %d: %w", r.id, err)
		}
	}

	// Drop old table and rename new
	if _, err := tx.Exec(`DROP TABLE test_results`); err != nil {
		tx.Rollback()
		return fmt.Errorf("drop old table: %w", err)
	}
	if _, err := tx.Exec(`ALTER TABLE test_results_new RENAME TO test_results`); err != nil {
		tx.Rollback()
		return fmt.Errorf("rename new table: %w", err)
	}

	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration: %w", err)
	}

	log.Printf("Migration: converted %d test result(s) to percentage scores", len(results))
	return nil
}

// migrateCourseRunIdentity adds the identity columns (semester, study_program,
// course_level, assigned_instructor_id, status) to the course_runs table if
// they do not exist, and sets a default status for pre-existing runs.
func migrateCourseRunIdentity(database *sql.DB) error {
	// Check if the 'status' column already exists (sentinel for migration being done)
	var colName sql.NullString
	err := database.QueryRow(`
		SELECT name FROM pragma_table_info('course_runs') WHERE name = 'status'
	`).Scan(&colName)
	if err == sql.ErrNoRows {
		// status column doesn't exist — proceed with migration
	} else if colName.Valid {
		// status column already exists — migration already applied
		return nil
	} else if err != nil {
		// Some other error (e.g. table doesn't exist yet) — skip; schema SQL will create it
		return nil
	}

	log.Println("Migration: adding identity columns to course_runs")

	// Add columns one by one
	columns := []struct {
		name, typ string
	}{
		{"semester", "TEXT"},
		{"study_program", "TEXT"},
		{"course_level", "TEXT"},
		{"assigned_instructor_id", "INTEGER REFERENCES users(id)"},
		{"status", "TEXT NOT NULL DEFAULT 'active'"},
	}

	for _, col := range columns {
		// Check if column already exists (in case partial migration was run)
		var exists sql.NullString
		err := database.QueryRow(`
			SELECT name FROM pragma_table_info('course_runs') WHERE name = ?`, col.name).Scan(&exists)
		if err == nil && exists.Valid {
			continue // column already exists
		}

		_, err = database.Exec(fmt.Sprintf("ALTER TABLE course_runs ADD COLUMN %s %s", col.name, col.typ))
		if err != nil {
			return fmt.Errorf("add column %s: %w", col.name, err)
		}
		log.Printf("Migration: added column %s to course_runs", col.name)
	}

	// Set status for pre-existing runs: 'completed' if end_date has passed, 'active' otherwise
	now := time.Now().Format("2006-01-02")
	_, err = database.Exec(`
		UPDATE course_runs SET status = CASE
			WHEN end_date < ? THEN 'completed'
			ELSE 'active'
		END WHERE status = 'active'`, now)
	if err != nil {
		return fmt.Errorf("set default status: %w", err)
	}

	log.Println("Migration: course_runs identity columns applied")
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

	// Run migrations after schema is applied
	if err := migratePointsToScoreLegacy(database); err != nil {
		return nil, fmt.Errorf("migration: %w", err)
	}

	// Migrate course_runs identity columns
	if err := migrateCourseRunIdentity(database); err != nil {
		return nil, fmt.Errorf("migration: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}
