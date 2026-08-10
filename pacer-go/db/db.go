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

	// Apply schema.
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

// migrateTestResultPercentages upgrades databases whose test results still use
// the old points column. Adding the new column and converting the data happen
// in one transaction, so the presence of percentage is also the idempotency
// marker. New databases already have percentage and skip this migration.
func migrateTestResultPercentages(database *sql.DB) error {
	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return err
	}
	var hasPoints, hasPercentage bool
	for rows.Next() {
		var cid, notNull, pk int
		var name, columnType string
		var defaultValue any
		if err := rows.Scan(&cid, &name, &columnType, &notNull, &defaultValue, &pk); err != nil {
			rows.Close()
			return err
		}
		hasPoints = hasPoints || name == "points"
		hasPercentage = hasPercentage || name == "percentage"
	}
	if err := rows.Close(); err != nil {
		return err
	}
	if hasPercentage || !hasPoints {
		return nil
	}

	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if _, err := tx.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
		return err
	}
	// Unknown test numbers retain their old numeric value, rather than having
	// an invented scale applied. NULL scores remain NULL.
	if _, err := tx.Exec(`
		UPDATE test_results AS result
		SET percentage = CASE (
			SELECT test.running_number
			FROM test_registrations AS registration
			JOIN tests AS test ON test.id = registration.test_id
			WHERE registration.id = result.test_registration_id
		)
			WHEN 1 THEN CAST(points AS REAL) / 60.0 * 100.0
			WHEN 2 THEN CAST(points AS REAL) / 60.0 * 100.0
			WHEN 3 THEN CAST(points AS REAL) / 30.0 * 100.0
			WHEN 4 THEN CAST(points AS REAL) / 60.0 * 100.0
			WHEN 5 THEN CAST(points AS REAL) / 60.0 * 100.0
			WHEN 6 THEN CAST(points AS REAL) / 30.0 * 100.0
			ELSE CAST(points AS REAL)
		END
		WHERE points IS NOT NULL`); err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return err
	}

	warningRows, err := database.Query(`
		SELECT result.id, test.running_number, result.percentage
		FROM test_results AS result
		JOIN test_registrations AS registration ON registration.id = result.test_registration_id
		JOIN tests AS test ON test.id = registration.test_id
		WHERE result.percentage IS NOT NULL
		  AND (test.running_number NOT BETWEEN 1 AND 6
		       OR result.percentage < 0 OR result.percentage > 100)
		ORDER BY result.id`)
	if err != nil {
		return err
	}
	defer warningRows.Close()
	for warningRows.Next() {
		var resultID, testNumber int64
		var percentage float64
		if err := warningRows.Scan(&resultID, &testNumber, &percentage); err != nil {
			return err
		}
		if testNumber < 1 || testNumber > 6 {
			log.Printf("WARNING: test result %d has unknown test number %d; old value retained as %g for manual review", resultID, testNumber, percentage)
		} else {
			log.Printf("WARNING: test result %d converted to out-of-range percentage %g%% for manual review", resultID, percentage)
		}
	}
	return warningRows.Err()
}
