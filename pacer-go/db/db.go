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

	// Apply schema, then upgrade databases created by the original points-based
	// schema.  This is deliberately run on every startup; the migration marker
	// makes the data conversion one-time and idempotent.
	if _, err := database.Exec(schemaSQL); err != nil {
		return nil, fmt.Errorf("apply schema: %w", err)
	}
	if err := migrateScores(database); err != nil {
		return nil, fmt.Errorf("migrate test scores: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

func migrateScores(database *sql.DB) error {
	if _, err := database.Exec(`CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)`); err != nil {
		return err
	}
	var applied int
	if err := database.QueryRow(`SELECT COUNT(*) FROM schema_migrations WHERE name = 'scores-to-percentages'`).Scan(&applied); err != nil {
		return err
	}
	if applied != 0 {
		return nil
	}

	// Old installations have points; new installations have percentage.
	var hasPoints, hasPercentage bool
	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return err
	}
	for rows.Next() {
		var cid int
		var name, typ string
		var notNull, pk int
		var def any
		if err := rows.Scan(&cid, &name, &typ, &notNull, &def, &pk); err != nil {
			rows.Close()
			return err
		}
		if name == "points" {
			hasPoints = true
		}
		if name == "percentage" {
			hasPercentage = true
		}
	}
	if err := rows.Close(); err != nil {
		return err
	}
	if !hasPoints {
		_, err = database.Exec(`INSERT INTO schema_migrations(name) VALUES ('scores-to-percentages')`)
		return err
	}
	if !hasPercentage {
		if _, err = database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
			return err
		}
	}

	// Report exceptional historical rows without changing them. Known rows are
	// converted exactly as recorded, including values outside the normal range.
	warnRows, err := database.Query(`
		SELECT tr.id, t.running_number, r.points,
		       r.points * 100.0 / CASE WHEN t.running_number IN (1,2,4,5) THEN 60 ELSE 30 END
		FROM test_results r JOIN test_registrations tr ON tr.id = r.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE r.points IS NOT NULL AND (t.running_number NOT BETWEEN 1 AND 6 OR
		      r.points * 100.0 / CASE WHEN t.running_number IN (1,2,4,5) THEN 60 ELSE 30 END NOT BETWEEN 0 AND 100)`)
	if err != nil {
		return err
	}
	for warnRows.Next() {
		var id, number int64
		var points, converted float64
		if err := warnRows.Scan(&id, &number, &points, &converted); err != nil {
			warnRows.Close()
			return err
		}
		log.Printf("WARNING: test result %d (test number %d, points %.4g) needs manual score review (converted %.4g)", id, number, points, converted)
	}
	if err := warnRows.Close(); err != nil {
		return err
	}

	if _, err = database.Exec(`UPDATE test_results SET percentage = points * 100.0 / CASE WHEN test_registration_id IN (SELECT tr.id FROM test_registrations tr JOIN tests t ON t.id = tr.test_id WHERE t.running_number IN (1,2,4,5)) THEN 60 ELSE 30 END WHERE points IS NOT NULL AND test_registration_id IN (SELECT tr.id FROM test_registrations tr JOIN tests t ON t.id = tr.test_id WHERE t.running_number BETWEEN 1 AND 6)`); err != nil {
		return err
	}
	_, err = database.Exec(`INSERT INTO schema_migrations(name) VALUES ('scores-to-percentages')`)
	return err
}
