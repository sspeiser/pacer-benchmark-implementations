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

// testDivisors maps test running_number to the points scale divisor.
// Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30.
var testDivisors = map[int]float64{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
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

	// Run data migrations
	if err := migrateTestResults(database); err != nil {
		return nil, fmt.Errorf("migrate test results: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// columnExists checks whether a column exists in the given table.
func columnExists(db *sql.DB, table, column string) bool {
	var name string
	err := db.QueryRow(fmt.Sprintf(`SELECT name FROM pragma_table_info('%s') WHERE name = ?`, table), column).Scan(&name)
	return err == nil
}

// migrateTestResults converts the legacy integer "points" column to a float "score"
// column stored as a percentage (0–100). It is idempotent: if "score" already exists,
// it is a no-op. If "points" still exists, existing rows are converted using the
// known per-test divisors before the column is replaced.
func migrateTestResults(db *sql.DB) error {
	// Already migrated — nothing to do.
	if columnExists(db, "test_results", "score") {
		return nil
	}

	// Check if old column exists; if not, schema is fresh (new table created by
	// schema.sql already has score column), nothing to migrate.
	if !columnExists(db, "test_results", "points") {
		return nil
	}

	// Disable foreign keys temporarily for the table rebuild.
	if _, err := db.Exec("PRAGMA foreign_keys = OFF"); err != nil {
		return fmt.Errorf("disable foreign keys: %w", err)
	}
	defer func() {
		db.Exec("PRAGMA foreign_keys = ON")
	}()

	// --- Phase 1: Collect data from the old table for in-memory conversion ---
	type oldRow struct {
		id                 int64
		testRegistrationID int64
		attended           bool
		points             sql.NullInt64
		passed             sql.NullInt64
		notes              string
		recordedAt         string // stored as text/iso8601
		recordedByID       int64
	}

	rows, err := db.Query(`
		SELECT id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id
		FROM test_results`)
	if err != nil {
		return fmt.Errorf("read old test_results: %w", err)
	}

	var oldRows []oldRow
	for rows.Next() {
		var r oldRow
		var attended int
		var recordedAt string
		var recordedByID sql.NullInt64
		if err := rows.Scan(&r.id, &r.testRegistrationID, &attended, &r.points, &r.passed, &r.notes, &recordedAt, &recordedByID); err != nil {
			rows.Close()
			return fmt.Errorf("scan old row: %w", err)
		}
		r.attended = attended == 1
		r.recordedAt = recordedAt
		if recordedByID.Valid {
			r.recordedByID = recordedByID.Int64
		} else {
			r.recordedByID = 0
		}
		oldRows = append(oldRows, r)
	}
	rows.Close()

	// --- Phase 2: Look up test running_number for each registration ---
	testDivisor := make(map[int64]float64) // test_registration_id -> divisor
	var warned []string

	for _, r := range oldRows {
		if _, ok := testDivisor[r.testRegistrationID]; ok {
			continue // already looked up
		}
		var runningNumber int
		err := db.QueryRow(`
			SELECT t.running_number FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			WHERE tr.id = ?`, r.testRegistrationID).Scan(&runningNumber)
		if err != nil {
			testDivisor[r.testRegistrationID] = 0 // unknown, will leave unconverted
			continue
		}
		div, known := testDivisors[runningNumber]
		if !known {
			warned = append(warned, fmt.Sprintf("test_result id=%d: registration %d -> test running_number %d has no known divisor; left unconverted", r.id, r.testRegistrationID, runningNumber))
			testDivisor[r.testRegistrationID] = 0
		} else {
			testDivisor[r.testRegistrationID] = div
		}
	}

	for _, w := range warned {
		log.Printf("MIGRATION WARNING: %s", w)
	}

	// --- Phase 3: Drop old table, create new one with score REAL ---
	if _, err := db.Exec(`CREATE TABLE test_results_new (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
		attended INTEGER NOT NULL DEFAULT 0,
		score REAL,
		passed INTEGER,
		notes TEXT NOT NULL DEFAULT '',
		recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
		recorded_by_id INTEGER NOT NULL REFERENCES users(id)
	)`); err != nil {
		return fmt.Errorf("create new table: %w", err)
	}

	// --- Phase 4: Insert converted rows ---
	for _, r := range oldRows {
		var score *float64
		if r.points.Valid {
			div := testDivisor[r.testRegistrationID]
			if div > 0 {
				s := float64(r.points.Int64) / div * 100
				score = &s
				if s < 0 || s > 100 {
					log.Printf("MIGRATION WARNING: test_result id=%d converted to %.2f (outside 0-100); stored as-is", r.id, s)
				}
			}
			// else: unknown divisor -> score stays nil (unconverted)
		}

		attendedInt := 0
		if r.attended {
			attendedInt = 1
		}

		var passedSQL interface{}
		if r.passed.Valid {
			p := int(r.passed.Int64)
			passedSQL = p
		} else {
			passedSQL = nil
		}

		_, err := db.Exec(`
			INSERT INTO test_results_new (id, test_registration_id, attended, score, passed, notes, recorded_at, recorded_by_id)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
			r.id, r.testRegistrationID, attendedInt, score, passedSQL, r.notes, r.recordedAt, r.recordedByID)
		if err != nil {
			return fmt.Errorf("insert row id=%d: %w", r.id, err)
		}
	}

	// --- Phase 5: Swap tables ---
	if _, err := db.Exec(`DROP TABLE test_results`); err != nil {
		// Clean up new table on failure
		db.Exec(`DROP TABLE IF EXISTS test_results_new`)
		return fmt.Errorf("drop old table: %w", err)
	}

	if _, err := db.Exec(`ALTER TABLE test_results_new RENAME TO test_results`); err != nil {
		return fmt.Errorf("rename new table: %w", err)
	}

	log.Printf("Migration complete: converted %d test result rows from points to score (percentage)", len(oldRows))
	return nil
}
