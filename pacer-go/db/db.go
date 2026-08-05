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

// migrateTestResultPercentages converts the former per-test points scale once.
// The migration marker makes startup safe after the conversion has completed.
func migrateTestResultPercentages(database *sql.DB) error {
	if _, err := database.Exec(`CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)`); err != nil {
		return err
	}
	var done int
	if err := database.QueryRow(`SELECT 1 FROM schema_migrations WHERE name = 'test_results_percentages'`).Scan(&done); err == nil {
		return nil
	} else if err != sql.ErrNoRows {
		return err
	}

	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return err
	}
	hasPoints := false
	for rows.Next() {
		var cid, notNull, pk int
		var name, typ string
		var defaultValue any
		if err := rows.Scan(&cid, &name, &typ, &notNull, &defaultValue, &pk); err != nil {
			rows.Close()
			return err
		}
		if name == "points" {
			hasPoints = true
		}
	}
	rows.Close()

	// A new database already has a percentage column and no historical values.
	if !hasPoints {
		_, err := database.Exec(`INSERT INTO schema_migrations (name) VALUES ('test_results_percentages')`)
		return err
	}

	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if _, err = tx.Exec(`ALTER TABLE test_results RENAME COLUMN points TO percentage`); err != nil {
		return err
	}

	// Keep unknown test numbers untouched: their former scale cannot be inferred.
	unknown, err := tx.Query(`
		SELECT res.id, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.percentage IS NOT NULL AND t.running_number NOT BETWEEN 1 AND 6`)
	if err != nil {
		return err
	}
	for unknown.Next() {
		var id int64
		var number int
		if err := unknown.Scan(&id, &number); err != nil {
			unknown.Close()
			return err
		}
		log.Printf("WARNING: test result %d has unknown test number %d; left unconverted", id, number)
	}
	unknown.Close()

	if _, err = tx.Exec(`
		UPDATE test_results
		SET percentage = percentage * 100.0 / (
			SELECT CASE t.running_number WHEN 3 THEN 30.0 WHEN 6 THEN 30.0 ELSE 60.0 END
			FROM test_registrations tr JOIN tests t ON t.id = tr.test_id
			WHERE tr.id = test_results.test_registration_id
		)
		WHERE percentage IS NOT NULL AND EXISTS (
			SELECT 1 FROM test_registrations tr JOIN tests t ON t.id = tr.test_id
			WHERE tr.id = test_results.test_registration_id AND t.running_number BETWEEN 1 AND 6
		)`); err != nil {
		return err
	}

	invalid, err := tx.Query(`SELECT id, percentage FROM test_results WHERE percentage IS NOT NULL AND (percentage < 0 OR percentage > 100)`)
	if err != nil {
		return err
	}
	for invalid.Next() {
		var id int64
		var percentage float64
		if err := invalid.Scan(&id, &percentage); err != nil {
			invalid.Close()
			return err
		}
		log.Printf("WARNING: test result %d converted to out-of-range percentage %g", id, percentage)
	}
	invalid.Close()
	if _, err = tx.Exec(`INSERT INTO schema_migrations (name) VALUES ('test_results_percentages')`); err != nil {
		return err
	}
	return tx.Commit()
}
