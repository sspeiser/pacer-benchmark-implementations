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

	// Run any pending migrations
	if err := migrate(database); err != nil {
		return nil, fmt.Errorf("migrate: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migrate runs any pending schema migrations.
// It detects the current shape of the test_results table and converts
// the old `points` column (unscaled integers) into the new `percentage`
// column (0-100 float).
func migrate(database *sql.DB) error {
	if err := migratePointsToPercentage(database); err != nil {
		return fmt.Errorf("migrate points→percentage: %w", err)
	}
	return nil
}

// migratePointsToPercentage converts the old `points` column on test_results
// into a `percentage` column. It is idempotent — if percentage already exists,
// it becomes a no-op.
func migratePointsToPercentage(database *sql.DB) error {
	// Check if migration has already been applied by looking for the new
	// `percentage` column. We query pragma_table_info (works in modernc/sqlite).
	var pctExists bool
	err := database.QueryRow(`SELECT COUNT(*) = 1 FROM pragma_table_info('test_results') WHERE name = 'percentage'`).Scan(&pctExists)
	if err != nil {
		return fmt.Errorf("check percentage column: %w", err)
	}
	if pctExists {
		// Already migrated — or never had the old shape. Either way, nothing to do.
		log.Println("Migration: test_results.percentage already present, skipping points→percentage migration")
		return nil
	}

	// Verify the old column exists (sanity check).
	var ptsExists bool
	err = database.QueryRow(`SELECT COUNT(*) = 1 FROM pragma_table_info('test_results') WHERE name = 'points'`).Scan(&ptsExists)
	if err != nil {
		return fmt.Errorf("check points column: %w", err)
	}
	if !ptsExists {
		// No points column either — table may be brand new with percentage from
		// schema.sql (IF NOT EXISTS). Nothing to migrate.
		return nil
	}

	log.Println("Migration: converting test_results.points → percentage")

	// Divisor table maps test running_number → old scale maximum.
	// Tests 1,2,4,5 were out of 60; tests 3,6 were out of 30.
	divisors := map[int]float64{
		1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30,
	}

	// Gather all test results that need conversion.
	rows, err := database.Query(`
		SELECT tr.id, res.test_registration_id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
	`)
	if err != nil {
		return fmt.Errorf("query test_results for migration: %w", err)
	}

	// Collect updates in-memory so we can do them all in one transaction.
	type update struct {
		resultID  int64
		percentage *float64 // nil = no score
		warned   bool
		message  string
	}
	var updates []update

	for rows.Next() {
		var resultID, regID int64
		var points sql.NullInt64
		var runningNumber int
		if err := rows.Scan(&resultID, &regID, &points, &runningNumber); err != nil {
			rows.Close()
			return fmt.Errorf("scan migration row: %w", err)
		}

		u := update{resultID: resultID}

		if !points.Valid {
			// No score — stays NULL.
			u.percentage = nil
		} else {
			div, ok := divisors[runningNumber]
			if !ok {
				// Unknown test number — cannot convert. Leave as-is (NULL percentage)
				// and surface a warning.
				u.percentage = nil
				u.warned = true
				u.message = fmt.Sprintf("test_results.id=%d: test running_number=%d has no known divisor, score points=%d left unconverted", resultID, runningNumber, points.Int64)
			} else {
				pct := float64(points.Int64) / div * 100.0
				pctVal := pct
				u.percentage = &pctVal
				// Check if the original score was genuinely out of range (data quality issue).
				if float64(points.Int64) > div || float64(points.Int64) < 0 {
					u.warned = true
					u.message = fmt.Sprintf("test_results.id=%d: points=%d out of scale [0,%g], converted percentage=%.2f is outside [0,100]", resultID, points.Int64, div, pct)
				}
			}
		}
		updates = append(updates, u)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterate migration rows: %w", err)
	}

	// Print warnings for any anomalous conversions.
	for _, u := range updates {
		if u.warned {
			log.Printf("Migration WARNING: %s", u.message)
		}
	}

	// Build the new table with the percentage column, copy over all data,
	// then swap tables. This is the standard SQLite migration pattern.
	tx, err := database.Begin()
	if err != nil {
		return fmt.Errorf("begin migration transaction: %w", err)
	}

	// Disable foreign keys temporarily for table rebuild.
	// (SQLite PRAGMA foreign_keys is connection-level; we must use SQL.)
	if _, err := tx.Exec("PRAGMA foreign_keys = OFF"); err != nil {
		return fmt.Errorf("disable foreign keys: %w", err)
	}

	// Create the new table with percentage column.
	_, err = tx.Exec(`
		CREATE TABLE test_results_new (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
			attended INTEGER NOT NULL DEFAULT 0,
			percentage REAL,
			passed INTEGER,
			notes TEXT NOT NULL DEFAULT '',
			recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
			recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)
	`)
	if err != nil {
		tx.Rollback()
		return fmt.Errorf("create test_results_new: %w", err)
	}

	// Copy all rows from old to new (without the converted percentage values yet).
	_, err = tx.Exec(`
		INSERT INTO test_results_new (id, test_registration_id, attended, passed, notes, recorded_at, recorded_by_id)
		SELECT id, test_registration_id, attended, passed, notes, recorded_at, recorded_by_id
		FROM test_results
	`)
	if err != nil {
		tx.Rollback()
		return fmt.Errorf("copy test_results: %w", err)
	}

	// Apply the converted percentage values.
	for _, u := range updates {
		if u.percentage != nil {
			if _, err := tx.Exec(`UPDATE test_results_new SET percentage = ? WHERE id = ?`,
				*u.percentage, u.resultID); err != nil {
				tx.Rollback()
				return fmt.Errorf("update percentage for id=%d: %w", u.resultID, err)
			}
		}
		// If u.percentage is nil the column stays NULL (its default).
	}

	// Drop old table and rename new one.
	if _, err := tx.Exec("DROP TABLE test_results"); err != nil {
		tx.Rollback()
		return fmt.Errorf("drop old test_results: %w", err)
	}
	if _, err := tx.Exec("ALTER TABLE test_results_new RENAME TO test_results"); err != nil {
		tx.Rollback()
		return fmt.Errorf("rename test_results_new: %w", err)
	}

	// Re-enable foreign keys.
	if _, err := tx.Exec("PRAGMA foreign_keys = ON"); err != nil {
		tx.Commit()
		return fmt.Errorf("re-enable foreign keys: %w", err)
	}

	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration: %w", err)
	}

	log.Printf("Migration: converted %d test result(s) from points → percentage", len(updates))
	return nil
}
