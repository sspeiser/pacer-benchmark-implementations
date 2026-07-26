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

	// Run migration (points → score percentage) — idempotent.
	if err := runPointsToScoreMigration(database); err != nil {
		log.Printf("WARNING: points-to-score migration failed: %v", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// runPointsToScoreMigration converts the test_results.points column (raw integer
// points on per-test scales) to test_results.score (REAL, 0-100 percentage).
//
// Divisors by test running_number: tests 1,2,4,5 → 60; tests 3,6 → 30.
// Null scores stay null. Test numbers outside 1-6 are left unconverted (null)
// and a warning is logged. Values that convert to outside 0-100 are stored as-is
// with a warning.
//
// The migration is idempotent: if the "score" column already exists, it is a no-op.
func runPointsToScoreMigration(database *sql.DB) error {
	// Check whether migration has already been applied.
	var scoreColExists int
	if err := database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'score'`).Scan(&scoreColExists); err != nil || scoreColExists == 0 {
		// "points" column may or may not exist; proceed with migration.
	} else {
		// Already migrated — nothing to do.
		return nil
	}

	// Step 1: Read all existing rows from test_results.
	rows, err := database.Query(`
		SELECT tr.id, tr.test_registration_id, tr.attended, tr.points, tr.passed,
		       tr.notes, tr.recorded_at, tr.recorded_by_id,
		       t.running_number
		FROM test_results tr
		JOIN test_registrations tre ON tre.id = tr.test_registration_id
		JOIN tests t ON t.id = tre.test_id`)
	if err != nil {
		return fmt.Errorf("migration: read test_results: %w", err)
	}
	defer rows.Close()

	type Row struct {
		ID                 int64
		TestRegID          int64
		Attended           bool
		Points             sql.NullInt64 // nullable integer (old raw points)
		Passed             sql.NullInt64
		Notes              string
		RecordedAt         string // stored as ISO text
		RecordedByID       int64
		TestRunningNumber  int
	}
	var rowsData []Row
	for rows.Next() {
		var r Row
		var attended sql.NullInt64
		if err := rows.Scan(&r.ID, &r.TestRegID, &attended, &r.Points, &r.Passed,
			&r.Notes, &r.RecordedAt, &r.RecordedByID, &r.TestRunningNumber); err != nil {
			return fmt.Errorf("migration: scan row: %w", err)
		}
		r.Attended = attended.Int64 == 1
		rowsData = append(rowsData, r)
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("migration: iterate rows: %w", err)
	}

	// Step 2: Build the converted values.
	type ConvertedRow struct {
		ID           int64
		TestRegID    int64
		Attended     bool
		Score        sql.NullFloat64 // nullable float (new percentage)
		Passed       sql.NullInt64
		Notes        string
		RecordedAt   string
		RecordedByID int64
	}
	var converted []ConvertedRow

	for _, r := range rowsData {
		cr := ConvertedRow{
			ID:           r.ID,
			TestRegID:    r.TestRegID,
			Attended:     r.Attended,
			Passed:       r.Passed,
			Notes:        r.Notes,
			RecordedAt:   r.RecordedAt,
			RecordedByID: r.RecordedByID,
		}

		if !r.Points.Valid {
			// No score recorded — stays null.
			continue
		}

		divisor := getDivisor(r.TestRunningNumber)
		if divisor == 0 {
			// Unknown test number (outside 1-6): leave unconverted, warn.
			log.Printf("MIGRATION WARNING: test_result id=%d (test running_number=%d) has unknown scale — left unconverted",
				r.ID, r.TestRunningNumber)
			continue
		}

		percentage := float64(r.Points.Int64) / float64(divisor) * 100.0

		// Warn if out of [0,100] range — do not clamp.
		if percentage < 0 || percentage > 100 {
			log.Printf("MIGRATION WARNING: test_result id=%d converted to %.2f%% (outside 0-100) — stored as-is",
				r.ID, percentage)
		}

		cr.Score = sql.NullFloat64{Valid: true, Float64: percentage}
		converted = append(converted, cr)
	}

	if len(converted) == 0 {
		// Nothing to update — table may be empty or already have only null scores.
		// Still rename the column if it exists.
		renamePointsColumn(database)
		return nil
	}

	// Step 3: Update existing rows with converted values, then rename column.
	tx, err := database.Begin()
	if err != nil {
		return fmt.Errorf("migration: begin tx: %w", err)
	}

	// Insert into a temporary table with the new schema.
	_, err = tx.Exec(`CREATE TABLE IF NOT EXISTS test_results_new (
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
		tx.Rollback()
		return fmt.Errorf("migration: create new table: %w", err)
	}

	for _, cr := range converted {
		_, err = tx.Exec(`INSERT OR REPLACE INTO test_results_new
			(id, test_registration_id, attended, score, passed, notes, recorded_at, recorded_by_id)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
			cr.ID, cr.TestRegID, boolToInt(cr.Attended), cr.Score, intOrNull(cr.Passed),
			cr.Notes, cr.RecordedAt, cr.RecordedByID)
		if err != nil {
			tx.Rollback()
			return fmt.Errorf("migration: insert row id=%d: %w", cr.ID, err)
		}
	}

	// Drop old table and rename new one.
	if _, err = tx.Exec(`DROP TABLE test_results`); err != nil {
		tx.Rollback()
		return fmt.Errorf("migration: drop old table: %w", err)
	}
	if _, err = tx.Exec(`ALTER TABLE test_results_new RENAME TO test_results`); err != nil {
		tx.Rollback()
		return fmt.Errorf("migration: rename new table: %w", err)
	}

	if err = tx.Commit(); err != nil {
		return fmt.Errorf("migration: commit: %w", err)
	}

	log.Printf("MIGRATION: converted %d test result(s) from points to percentage", len(converted))
	return nil
}

// getDivisor returns the point-scale divisor for a given test running_number.
// Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30.
// Returns 0 if the test number has no known scale (outside 1-6).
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

// boolToInt converts a bool to 1 or 0 for SQLite storage.
func boolToInt(b bool) int {
	if b {
		return 1
	}
	return 0
}

// intOrNull returns nil if the NullInt64 is invalid, else a pointer to the value.
func intOrNull(n sql.NullInt64) *int64 {
	if !n.Valid {
		return nil
	}
	return &n.Int64
}

// renamePointsColumn renames "points" to "score" using table recreation if needed.
func renamePointsColumn(database *sql.DB) {
	var pointsColExists int
	database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'`).Scan(&pointsColExists)
	if pointsColExists == 0 {
		return // nothing to rename
	}

	// Check if score column already exists (edge case: both could coexist briefly)
	var scoreColExists int
	database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'score'`).Scan(&scoreColExists)
	if scoreColExists > 0 {
		// Both columns exist — drop the old one.
		database.Exec(`ALTER TABLE test_results DROP COLUMN points`)
		return
	}

	// Use ALTER TABLE ... RENAME COLUMN (SQLite 3.25+)
	_, err := database.Exec(`ALTER TABLE test_results RENAME COLUMN points TO score`)
	if err != nil {
		log.Printf("MIGRATION WARNING: could not rename points column: %v", err)
	}
}
