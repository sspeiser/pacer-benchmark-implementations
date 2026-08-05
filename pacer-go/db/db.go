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
	if err := migrateTestResultPercentages(database); err != nil {
		return nil, fmt.Errorf("migrate test result percentages: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migrateTestResultPercentages converts the old, test-specific points scale once.
// The marker makes startup safe to repeat and preserves results recorded afterwards.
func migrateTestResultPercentages(database *sql.DB) error {
	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	if _, err := tx.Exec(`CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)`); err != nil {
		return err
	}
	var applied int
	if err := tx.QueryRow(`SELECT COUNT(*) FROM schema_migrations WHERE name = 'test_results_percentages_v1'`).Scan(&applied); err != nil {
		return err
	}
	if applied != 0 {
		return tx.Commit()
	}

	// Databases created before this change have an INTEGER points column.
	// SQLite preserves existing values while renaming it, after which REAL values
	// can be stored in the new percentage column.
	var hasPoints, hasPercentage bool
	rows, err := tx.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return err
	}
	for rows.Next() {
		var cid int
		var name, typ string
		var notNull, pk int
		var defaultValue sql.NullString
		if err := rows.Scan(&cid, &name, &typ, &notNull, &defaultValue, &pk); err != nil {
			rows.Close()
			return err
		}
		hasPoints = hasPoints || name == "points"
		hasPercentage = hasPercentage || name == "percentage"
	}
	rows.Close()
	if hasPoints && !hasPercentage {
		if _, err := tx.Exec(`ALTER TABLE test_results RENAME COLUMN points TO percentage`); err != nil {
			return err
		}
	}

	// The test running number is the historical scale identifier.
	if _, err := tx.Exec(`
		UPDATE test_results
		SET percentage = percentage * 100.0 / CASE t.running_number
			WHEN 1 THEN 60 WHEN 2 THEN 60 WHEN 3 THEN 30
			WHEN 4 THEN 60 WHEN 5 THEN 60 WHEN 6 THEN 30 END
		FROM test_registrations tr JOIN tests t ON t.id = tr.test_id
		WHERE tr.id = test_results.test_registration_id
		  AND test_results.percentage IS NOT NULL
		  AND t.running_number BETWEEN 1 AND 6`); err != nil {
		return err
	}

	// Do not alter questionable values: write a clear startup warning for manual review.
	warnings, err := tx.Query(`
		SELECT res.id, t.running_number, res.percentage
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.percentage IS NOT NULL
		  AND (t.running_number NOT BETWEEN 1 AND 6 OR (t.running_number BETWEEN 1 AND 6 AND (res.percentage < 0 OR res.percentage > 100)))`)
	if err != nil {
		return err
	}
	for warnings.Next() {
		var id int64
		var number int
		var value float64
		if err := warnings.Scan(&id, &number, &value); err != nil {
			warnings.Close()
			return err
		}
		log.Printf("WARNING: test result %d (test #%d) requires manual score review; value is %g", id, number, value)
	}
	warnings.Close()
	if _, err := tx.Exec(`INSERT INTO schema_migrations (name) VALUES ('test_results_percentages_v1')`); err != nil {
		return err
	}
	return tx.Commit()
}
