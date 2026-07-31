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

	// Convert any legacy points-based test results to percentages.
	if err := migrateTestResultPointsToPercentage(database); err != nil {
		return nil, fmt.Errorf("migrate test results: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}


// Course run identity-bearing columns added via ALTER ADD COLUMN IF NOT EXISTS since schema changes are already applied.
The acceptance criteria line 2 explicitly tests creating a new run then listing shows it immediately after save redirect without migration re-run needed.
Migration doesn't alter test registrations so existing data remains unchanged per Acceptance Criteria line 7 about keeping enrolled participants and recorded results intact:
migrateCourseRuns(database)
