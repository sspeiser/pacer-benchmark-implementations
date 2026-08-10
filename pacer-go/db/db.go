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

	if err := migratePointsToScore(database); err != nil {
		return nil, fmt.Errorf("migrate points to score: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToScore converts the legacy test_results.points column (raw
// points on a per-test scale) into a score percentage (0-100). Historical
// scales: tests 1, 2, 4, 5 were out of 60 points; tests 3 and 6 out of 30.
// Idempotent: it only runs when the legacy column is still present.
func migratePointsToScore(database *sql.DB) error {
	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return err
	}
	hasPoints := false
	for rows.Next() {
		var cid int
		var name, colType string
		var notNull, pk int
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &colType, &notNull, &dflt, &pk); err != nil {
			rows.Close()
			return err
		}
		if name == "points" {
			hasPoints = true
		}
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return err
	}
	if !hasPoints {
		return nil
	}

	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	if _, err := tx.Exec(`ALTER TABLE test_results RENAME COLUMN points TO score`); err != nil {
		return err
	}
	// Convert known scales. Results on tests outside 1-6 have no known scale
	// and are left as-is (warned about below).
	if _, err := tx.Exec(`
		UPDATE test_results SET score = score * 100.0 / 60.0
		WHERE score IS NOT NULL AND test_registration_id IN (
			SELECT tr.id FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			WHERE t.running_number IN (1, 2, 4, 5)
		)`); err != nil {
		return err
	}
	if _, err := tx.Exec(`
		UPDATE test_results SET score = score * 100.0 / 30.0
		WHERE score IS NOT NULL AND test_registration_id IN (
			SELECT tr.id FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			WHERE t.running_number IN (3, 6)
		)`); err != nil {
		return err
	}

	warn := func(query, format string) error {
		wr, err := tx.Query(query)
		if err != nil {
			return err
		}
		defer wr.Close()
		for wr.Next() {
			var id, runningNumber int64
			var score float64
			if err := wr.Scan(&id, &runningNumber, &score); err != nil {
				return err
			}
			log.Printf(format, id, runningNumber, score)
		}
		return wr.Err()
	}
	if err := warn(`
		SELECT res.id, t.running_number, res.score
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.score IS NOT NULL AND t.running_number NOT IN (1, 2, 3, 4, 5, 6)`,
		"WARNING: test_results row %d is for test number %d, which has no known points scale; its value %v was left unconverted — review by hand"); err != nil {
		return err
	}
	if err := warn(`
		SELECT res.id, t.running_number, res.score
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.score IS NOT NULL AND t.running_number IN (1, 2, 3, 4, 5, 6)
		  AND (res.score < 0 OR res.score > 100)`,
		"WARNING: test_results row %d (test number %d) converted to %v%%, outside 0-100; the original points value was not on the expected scale — review by hand"); err != nil {
		return err
	}

	if err := tx.Commit(); err != nil {
		return err
	}
	log.Printf("Migrated test_results.points to score percentage")
	return nil
}
