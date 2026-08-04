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

// migrateTestResults converts the legacy `points` column to `score` (percentage 0-100).
// Tests 1,2,4,5 use divisor 60; tests 3,6 use divisor 30.
// Results for unknown test numbers (>6 or result outside 0-100) are left unconverted with a warning.
func migrateTestResults(database *sql.DB) error {
	// Check if legacy `points` column exists
	var count int
	err := database.QueryRow(`
		SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'
	`).Scan(&count)
	if err != nil || count == 0 {
		// Already migrated or new table — nothing to do
		return nil
	}

	log.Println("Migrating test_results: points → score (percentage)")

	// Gather all existing results with their test running_number
	rows, err := database.Query(`
		SELECT tr.id, tr.test_registration_id, tr.attended, tr.points, tr.passed, tr.notes,
		       tr.recorded_at, tr.recorded_by_id, t.running_number
		FROM test_results tr
		JOIN test_registrations reg ON reg.id = tr.test_registration_id
		JOIN tests t ON t.id = reg.test_id
	`)
	if err != nil {
		return fmt.Errorf("migrate query: %w", err)
	}
	defer rows.Close()

	type resultRow struct {
		id             int64
		regID          int64
		attended       bool
		points         *int
		passed         *bool
		notes          string
		recordedAt     string
		recordedByID   int64
		testNum        int
	}

	var results []resultRow
	for rows.Next() {
		var r resultRow
		var pts sql.NullInt64
		var passed sql.NullInt64
		if err := rows.Scan(
			&r.id, &r.regID, &r.attended, &pts, &passed,
			&r.notes, &r.recordedAt, &r.recordedByID, &r.testNum,
		); err != nil {
			return fmt.Errorf("scan result: %w", err)
		}
		if pts.Valid {
			p := int(pts.Int64)
			r.points = &p
		}
		if passed.Valid {
			p := passed.Int64 == 1
			r.passed = &p
		}
		results = append(results, r)
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("scan results: %w", err)
	}

	// Divisor map by test running_number (1-indexed)
	divisors := map[int]float64{
		1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30,
	}

	tx, err := database.Begin()
	if err != nil {
		return fmt.Errorf("begin tx: %w", err)
	}

	// Drop foreign keys temporarily to allow schema changes (SQLite limitation)
	tx.Exec(`PRAGMA foreign_keys = OFF`)

	// Create temporary table for new data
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
		)
	`)
	if err != nil {
		tx.Rollback()
		return fmt.Errorf("create new table: %w", err)
	}

	// Insert converted data
	stmt, err := tx.Prepare(`
		INSERT INTO test_results_new (id, test_registration_id, attended, score, passed, notes, recorded_at, recorded_by_id)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?)
	`)
	if err != nil {
		tx.Rollback()
		return fmt.Errorf("prepare insert: %w", err)
	}

	for _, r := range results {
		var score *float64
		if r.points != nil {
			d, ok := divisors[r.testNum]
			if !ok || r.testNum < 1 || r.testNum > 6 {
				// Unknown test number — leave unconverted
				log.Printf("WARNING: test_result id=%d, test_num=%d has no known divisor; leaving unconverted",
					r.id, r.testNum)
			} else {
				pct := float64(*r.points) / d * 100.0
				if pct < 0 || pct > 100 {
					// Score outside 0-100 after conversion — data quality issue, don't clamp
					log.Printf("WARNING: test_result id=%d converts to %.2f%% (outside 0-100); storing unclamped",
						r.id, pct)
				}
				score = &pct
			}
		}

		_, err := stmt.Exec(
			r.id,
			r.regID,
			boolToInt(r.attended),
			score,
			ptrIntFromPtr(r.passed),
			r.notes,
			r.recordedAt,
			r.recordedByID,
		)
		if err != nil {
			stmt.Close()
			tx.Rollback()
			return fmt.Errorf("insert result id=%d: %w", r.id, err)
		}
	}
	stmt.Close()

	// Drop old table and rename new
	_, err = tx.Exec(`DROP TABLE test_results`)
	if err != nil {
		tx.Rollback()
		return fmt.Errorf("drop old table: %w", err)
	}
	_, err = tx.Exec(`ALTER TABLE test_results_new RENAME TO test_results`)
	if err != nil {
		tx.Rollback()
		return fmt.Errorf("rename new table: %w", err)
	}

	// Re-enable foreign keys
	tx.Exec(`PRAGMA foreign_keys = ON`)

	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration: %w", err)
	}

	log.Println("Migration complete: test_results points → score")
	return nil
}

func boolToInt(b bool) int {
	if b {
		return 1
	}
	return 0
}

func ptrIntFromPtr(v *bool) *int {
	if v == nil {
		return nil
	}
	i := boolToInt(*v)
	return &i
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

	// Run data migration if needed
	if err := migrateTestResults(database); err != nil {
		return nil, fmt.Errorf("migrate test_results: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}
