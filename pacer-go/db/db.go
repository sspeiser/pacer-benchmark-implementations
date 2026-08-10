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

	if err := migratePointsToPercent(database); err != nil {
		return nil, fmt.Errorf("migrate points to percent: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToPercent converts test_results.points (raw points on a
// per-test scale: tests 1,2,4,5 out of 60; tests 3,6 out of 30) into
// score_percent (0-100). The presence of the score_percent column marks the
// migration as done, so it runs at most once per database.
func migratePointsToPercent(database *sql.DB) error {
	var hasScorePercent bool
	err := database.QueryRow(`SELECT COUNT(*) > 0 FROM pragma_table_info('test_results') WHERE name = 'score_percent'`).
		Scan(&hasScorePercent)
	if err != nil {
		return err
	}
	if hasScorePercent {
		return nil
	}

	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	if _, err := tx.Exec(`ALTER TABLE test_results RENAME COLUMN points TO score_percent`); err != nil {
		return err
	}

	// Tests outside 1-6 have no known scale: leave those rows unconverted
	// and flag them for review by hand.
	rows, err := tx.Query(`
		SELECT res.id, res.score_percent, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.score_percent IS NOT NULL AND t.running_number NOT BETWEEN 1 AND 6`)
	if err != nil {
		return err
	}
	for rows.Next() {
		var id, testNum int64
		var pts float64
		if err := rows.Scan(&id, &pts, &testNum); err != nil {
			rows.Close()
			return err
		}
		log.Printf("WARNING: test_results row %d has %v points on test number %d, which has no known scale; left unconverted — review by hand", id, pts, testNum)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return err
	}

	if _, err := tx.Exec(`
		UPDATE test_results
		SET score_percent = score_percent * 100.0 / (
			SELECT CASE WHEN t.running_number IN (3, 6) THEN 30.0 ELSE 60.0 END
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			WHERE tr.id = test_results.test_registration_id
		)
		WHERE score_percent IS NOT NULL
		  AND (SELECT t.running_number
		       FROM test_registrations tr
		       JOIN tests t ON t.id = tr.test_id
		       WHERE tr.id = test_results.test_registration_id) BETWEEN 1 AND 6`); err != nil {
		return err
	}

	// A converted value outside 0-100 means the original score was never on
	// the scale it claims. Store it as-is (no clamping) and flag it.
	rows, err = tx.Query(`SELECT id, score_percent FROM test_results WHERE score_percent NOT BETWEEN 0 AND 100`)
	if err != nil {
		return err
	}
	for rows.Next() {
		var id int64
		var pct float64
		if err := rows.Scan(&id, &pct); err != nil {
			rows.Close()
			return err
		}
		log.Printf("WARNING: test_results row %d converted to %v%%, outside 0-100; original score was not on its test's scale — review by hand", id, pct)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return err
	}

	if err := tx.Commit(); err != nil {
		return err
	}
	log.Printf("Migrated test_results.points to score_percent")
	return nil
}
