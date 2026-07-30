package db

import (
	"database/sql"
	_ "embed"
	"fmt"
	"log"
	"strings"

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

	if err := migratePointsToPercentage(database); err != nil {
		log.Printf("migration error: %v", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

func migratePointsToPercentage(db *sql.DB) error {
	// 1. Add column if not exists
	_, err := db.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`)
	if err != nil {
		if !strings.Contains(err.Error(), "duplicate column name") {
			return fmt.Errorf("failed to add percentage column: %w", err)
		}
	}

	// 2. Fetch rows to convert: where points is NOT NULL and percentage IS NULL
	rows, err := db.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations reg ON tr.test_registration_id = reg.id
		JOIN tests t ON reg.test_id = t.id
		WHERE tr.points IS NOT NULL AND tr.percentage IS NULL
	`)
	if err != nil {
		return fmt.Errorf("failed to query for migration: %w", err)
	}
	defer rows.Close()

	for rows.Next() {
		var id int64
		var points sql.NullInt64
		var runningNum int
		if err := rows.Scan(&id, &points, &runningNum); err != nil {
			log.Printf("error scanning row for migration: %v", err)
			continue
		}

		divisor := 0
		switch runningNum {
		case 1, 2, 4, 5: divisor = 60
		case 3, 6: divisor = 30
		}

		if divisor == 0 {
			log.Printf("WARNING: Test result ID %d has no known scale (test number %d). Leaving unconverted.", id, runningNum)
			continue
		}

		pct := float64(points.Int64) / float64(divisor) * 100
		if pct < 0 || pct > 100 {
			log.Printf("WARNING: Test result ID %d converts to out-of-range percentage %.2f (points %d, test number %d).", id, pct, points.Int64, runningNum)
		}

		_, err := db.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, pct, id)
		if err != nil {
			log.Printf("error updating result ID %d: %v", id, err)
		}
	}
	return nil
}
