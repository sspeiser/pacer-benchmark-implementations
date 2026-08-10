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

	// Apply schema, then migrate databases created by older releases.
	if _, err := database.Exec(schemaSQL); err != nil {
		database.Close()
		return nil, fmt.Errorf("apply schema: %w", err)
	}
	if err := migrateTestResultPercentages(database); err != nil {
		database.Close()
		return nil, fmt.Errorf("migrate test result percentages: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

const testResultPercentageMigration = "test_results_points_to_percentage_v1"

// migrateTestResultPercentages converts scores that predate percentage storage.
// The marker and data update are committed together so startup is idempotent.
func migrateTestResultPercentages(database *sql.DB) error {
	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	if _, err := tx.Exec(`CREATE TABLE IF NOT EXISTS schema_migrations (
		name TEXT PRIMARY KEY,
		applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
	)`); err != nil {
		return err
	}

	var applied int
	if err := tx.QueryRow(`SELECT COUNT(*) FROM schema_migrations WHERE name = ?`, testResultPercentageMigration).Scan(&applied); err != nil {
		return err
	}
	if applied != 0 {
		return tx.Commit()
	}

	columns, err := tx.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return err
	}
	hasPoints, hasPercentage := false, false
	for columns.Next() {
		var cid, notNull, primaryKey int
		var name, columnType string
		var defaultValue any
		if err := columns.Scan(&cid, &name, &columnType, &notNull, &defaultValue, &primaryKey); err != nil {
			columns.Close()
			return err
		}
		switch name {
		case "points":
			hasPoints = true
		case "percentage":
			hasPercentage = true
		}
	}
	if err := columns.Close(); err != nil {
		return err
	}

	// A new database already has the percentage column and no historical rows.
	// An old database is renamed and converted exactly once in this transaction.
	if hasPoints {
		if hasPercentage {
			return fmt.Errorf("test_results has both points and percentage columns")
		}
		if _, err := tx.Exec(`ALTER TABLE test_results RENAME COLUMN points TO percentage`); err != nil {
			return err
		}

		unknown, err := tx.Query(`
			SELECT trr.id, t.running_number, trr.percentage
			FROM test_results trr
			JOIN test_registrations reg ON reg.id = trr.test_registration_id
			JOIN tests t ON t.id = reg.test_id
			WHERE trr.percentage IS NOT NULL AND t.running_number NOT BETWEEN 1 AND 6`)
		if err != nil {
			return err
		}
		for unknown.Next() {
			var id, testNumber int64
			var score float64
			if err := unknown.Scan(&id, &testNumber, &score); err != nil {
				unknown.Close()
				return err
			}
			log.Printf("WARNING: test result %d has unknown test number %d; score %g was not converted", id, testNumber, score)
		}
		if err := unknown.Close(); err != nil {
			return err
		}

		if _, err := tx.Exec(`
			UPDATE test_results
			SET percentage = percentage * 100.0 / CASE
				WHEN (SELECT t.running_number FROM test_registrations reg JOIN tests t ON t.id = reg.test_id WHERE reg.id = test_results.test_registration_id) IN (3, 6) THEN 30.0
				ELSE 60.0
			END
			WHERE percentage IS NOT NULL
			  AND (SELECT t.running_number FROM test_registrations reg JOIN tests t ON t.id = reg.test_id WHERE reg.id = test_results.test_registration_id) BETWEEN 1 AND 6`); err != nil {
			return err
		}

		invalid, err := tx.Query(`
			SELECT trr.id, t.running_number, trr.percentage
			FROM test_results trr
			JOIN test_registrations reg ON reg.id = trr.test_registration_id
			JOIN tests t ON t.id = reg.test_id
			WHERE t.running_number BETWEEN 1 AND 6
			  AND trr.percentage IS NOT NULL
			  AND (trr.percentage < 0 OR trr.percentage > 100)`)
		if err != nil {
			return err
		}
		for invalid.Next() {
			var id, testNumber int64
			var percentage float64
			if err := invalid.Scan(&id, &testNumber, &percentage); err != nil {
				invalid.Close()
				return err
			}
			log.Printf("WARNING: test result %d for test number %d converted to out-of-range percentage %g", id, testNumber, percentage)
		}
		if err := invalid.Close(); err != nil {
			return err
		}
	} else if !hasPercentage {
		return fmt.Errorf("test_results has neither points nor percentage column")
	}

	if _, err := tx.Exec(`INSERT INTO schema_migrations (name) VALUES (?)`, testResultPercentageMigration); err != nil {
		return err
	}
	return tx.Commit()
}
