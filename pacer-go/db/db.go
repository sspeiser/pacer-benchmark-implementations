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

	// Migrations
	migrateAddMaxPoints(database)
	migrateConvertPointsToPercent(database)

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migrateAddMaxPoints adds the max_points column to tests if missing.
func migrateAddMaxPoints(db *sql.DB) {
	_, err := db.Exec(`SELECT max_points FROM tests LIMIT 1`)
	if err == nil {
		return // already exists
	}
	log.Println("Migration: adding max_points column to tests")
	if _, err := db.Exec(`ALTER TABLE tests ADD COLUMN max_points INTEGER NOT NULL DEFAULT 0`); err != nil {
		log.Printf("Warning: could not add max_points: %v", err)
		return
	}
	// Set max_points = 100 for all tests — scores are stored as percentages (0-100)
	if _, err := db.Exec(`UPDATE tests SET max_points = 100 WHERE max_points = 0`); err != nil {
		log.Printf("Warning: could not populate max_points: %v", err)
	}
}

// migrateConvertPointsToPercent converts existing raw points to percentage (0-100)
// using each test's own scale. Runs on every boot so it's safe if already run.
func migrateConvertPointsToPercent(db *sql.DB) {
	var exists int
	if err := db.QueryRow(`SELECT 1 FROM sqlite_master WHERE type='table' AND name='test_results'`).Scan(&exists); err != nil {
		return
	}
	// Only convert when max_points is positive (migration has run)
	rows, err := db.Query(`
		SELECT tr.id, tr.points, t.max_points
		FROM test_results tr
		JOIN test_registrations reg ON reg.id = tr.test_registration_id
		JOIN tests t ON t.id = reg.test_id
		WHERE tr.points IS NOT NULL AND t.max_points > 0`)
	if err != nil {
		return
	}
	defer rows.Close()
	for rows.Next() {
		var id int64
		var points sql.NullInt64
		var maxPoints int64
		if err := rows.Scan(&id, &points, &maxPoints); err != nil {
			continue
		}
		if !points.Valid || maxPoints == 0 {
			continue
		}
		pct := (points.Int64 * 100) / maxPoints
		db.Exec(`UPDATE test_results SET points = ? WHERE id = ?`, pct, id)
	}
}
