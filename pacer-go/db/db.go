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

	// Run one-time migration: convert points → score if the old column exists.
	if err := migratePointsToScore(database); err != nil {
		log.Printf("WARNING: migration failed: %v", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToScore converts the legacy integer "points" column to a REAL
// "score" column stored as a percentage (0-100). It is idempotent: if the
// table already has a "score" column (new installs or previously migrated),
// nothing happens.
func migratePointsToScore(database *sql.DB) error {
	// Check whether the legacy "points" column exists.
	var pointsColExists, scoreColExists bool
	var tmp int
	if err := database.QueryRow(`SELECT 1 FROM pragma_table_info('test_results') WHERE name = 'points'`).Scan(&tmp); err == nil {
		pointsColExists = true
	}
	if err := database.QueryRow(`SELECT 1 FROM pragma_table_info('test_results') WHERE name = 'score'`).Scan(&tmp); err == nil {
		scoreColExists = true
	}
	if !pointsColExists || scoreColExists {
		return nil // nothing to do
	}

	// Add the new column.
	if _, err := database.Exec("ALTER TABLE test_results ADD COLUMN score REAL"); err != nil {
		return fmt.Errorf("add score column: %w", err)
	}

	// Surface results whose test running_number is outside 1-6 (no known scale).
	outlierRows, err := database.Query(`
		SELECT tr.id, t.running_number, tr.points
		FROM test_results tr
		JOIN test_registrations reg ON reg.id = tr.test_registration_id
		JOIN tests t ON t.id = reg.test_id
		WHERE tr.points IS NOT NULL
		  AND (t.running_number < 1 OR t.running_number > 6)`)
	if err == nil {
		defer outlierRows.Close()
		for outlierRows.Next() {
			var id, rn int
			var pts int
			if err := outlierRows.Scan(&id, &rn, &pts); err == nil {
				log.Printf("MIGRATION WARNING: test_result %d has points=%d on test #"+
					"%d (outside known scale 1-6) — left unconverted", id, pts, rn)
			}
		}
		outlierRows.Close()
	}

	// Convert known test numbers.
	const convertSQL = `UPDATE test_results SET score = points * 100.0 / (
		SELECT CASE t.running_number
			WHEN 3 THEN 30 WHEN 6 THEN 30 ELSE 60 END
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		WHERE tr.id = test_results.test_registration_id
	) WHERE points IS NOT NULL AND (
		SELECT t.running_number
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		WHERE tr.id = test_results.test_registration_id
	) BETWEEN 1 AND 6`

	if _, err := database.Exec(convertSQL); err != nil {
		return fmt.Errorf("convert points to score: %w", err)
	}

	// Surface converted values that landed outside 0-100 (data-quality issue).
	outOfRange, err := database.Query(`
		SELECT tr.id, t.running_number, tr.points, tr.score
		FROM test_results tr
		JOIN test_registrations reg ON reg.id = tr.test_registration_id
		JOIN tests t ON t.id = reg.test_id
		WHERE tr.score IS NOT NULL AND (tr.score < 0 OR tr.score > 100)`)
	if err == nil {
		defer outOfRange.Close()
		for outOfRange.Next() {
			var id, rn int
			var pts float64
			var score float64
			if err := outOfRange.Scan(&id, &rn, &pts, &score); err == nil {
				log.Printf("MIGRATION WARNING: test_result %d converted points=%g "+
					"→ score=%g on test #%d (outside 0-100 range)", id, pts, score, rn)
			}
		}
		outOfRange.Close()
	}

	log.Println("Migration: test_results.points → score completed")
	return nil
}
