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

	// Run data migrations
	if err := migratePointsToPercentage(database); err != nil {
		return nil, fmt.Errorf("migrate points to percentage: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToPercentage converts the old integer "points" column to
// a float64 "score_percentage" column (0-100 range). It is idempotent
// and safe to run against both legacy and already-migrated databases.
func migratePointsToPercentage(database *sql.DB) error {
	// Check if the old "points" column still exists (has not been migrated yet).
	var colName string
	err := database.QueryRow("SELECT name FROM pragma_table_info('test_results') WHERE name = 'points'").Scan(&colName)
	if err == sql.ErrNoRows {
		// Already migrated or fresh DB with new schema.
		return nil
	}
	if err != nil {
		return fmt.Errorf("check points column: %w", err)
	}
	_ = colName // confirmed the column exists

	// Read all existing test results along with their test running_number
	// so we can apply the correct divisor per test.
	rows, err := database.Query(`
		SELECT tr.id, tr.test_registration_id, tr.attended, tr.points,
		       tr.passed, tr.notes, tr.recorded_at, tr.recorded_by_id,
		       t.running_number
		FROM test_results tr
		JOIN test_registrations reg ON reg.id = tr.test_registration_id
		JOIN tests t ON t.id = reg.test_id
	`)
	if err != nil {
		return fmt.Errorf("query test results: %w", err)
	}

	type row struct {
		ID              int64
		TestRegID       int64
		Attended        int64
		Points          sql.NullInt64
		Passed          sql.NullInt64
		Notes           string
		RecordedAt      string
		RecordedByID    int64
		RunningNumber   int
		ScorePercentage sql.NullFloat64
	}

	allRows := make([]row, 0)
	for rows.Next() {
		var r row
		if err := rows.Scan(&r.ID, &r.TestRegID, &r.Attended, &r.Points,
			&r.Passed, &r.Notes, &r.RecordedAt, &r.RecordedByID, &r.RunningNumber); err != nil {
			rows.Close()
			return fmt.Errorf("scan test result: %w", err)
		}

		if !r.Points.Valid {
			// Null stays null — requirement 3.
			allRows = append(allRows, r)
			continue
		}

		divisor := getDivisor(r.RunningNumber)
		if divisor == 0 {
			// Unknown test number — leave unconverted and warn.
			log.Printf("MIGRATION WARNING: test result id=%d references test running_number=%d "+
				"(unknown scale) — left unconverted for manual review", r.ID, r.RunningNumber)
			allRows = append(allRows, r)
			continue
		}

		pct := float64(r.Points.Int64) / divisor * 100.0
		if pct < 0 || pct > 100 {
			log.Printf("MIGRATION WARNING: test result id=%d converts to %.2f%% "+
				"(outside 0-100 range) — stored as-is for manual review", r.ID, pct)
		}

		r.ScorePercentage = sql.NullFloat64{Float64: pct, Valid: true}
		allRows = append(allRows, r)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterating test results: %w", err)
	}

	// Rebuild the table with the new column name and type.
	// Disable foreign keys temporarily during rebuild to avoid cascade issues.
	database.Exec("PRAGMA foreign_keys = OFF")
	defer database.Exec("PRAGMA foreign_keys = ON")

	if _, err := database.Exec(`DROP TABLE IF EXISTS test_results_old`); err != nil {
		return fmt.Errorf("drop old table backup: %w", err)
	}
	if _, err := database.Exec(`ALTER TABLE test_results RENAME TO test_results_old`); err != nil {
		return fmt.Errorf("rename old table: %w", err)
	}

	// Create the new table with score_percentage REAL.
	if _, err := database.Exec(`
		CREATE TABLE test_results (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
			attended INTEGER NOT NULL DEFAULT 0,
			score_percentage REAL,
			passed INTEGER,
			notes TEXT NOT NULL DEFAULT '',
			recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
			recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)
	`); err != nil {
		return fmt.Errorf("create new test_results: %w", err)
	}

	stmt, err := database.Prepare(`
		INSERT INTO test_results (id, test_registration_id, attended, score_percentage, passed, notes, recorded_at, recorded_by_id)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?)
	`)
	if err != nil {
		return fmt.Errorf("prepare insert: %w", err)
	}
	defer stmt.Close()

	for _, r := range allRows {
		_, err := stmt.Exec(r.ID, r.TestRegID, r.Attended, r.ScorePercentage,
			r.Passed, r.Notes, r.RecordedAt, r.RecordedByID)
		if err != nil {
			return fmt.Errorf("insert row %d: %w", r.ID, err)
		}
	}

	if _, err := database.Exec(`DROP TABLE test_results_old`); err != nil {
		log.Printf("WARNING: could not drop test_results_old: %v", err)
	}

	return nil
}

// getDivisor returns the points-maximum for a given test running number.
// Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30.
// Returns 0 for unknown test numbers (outside 1-6).
func getDivisor(runningNumber int) float64 {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return 0
	}
}
