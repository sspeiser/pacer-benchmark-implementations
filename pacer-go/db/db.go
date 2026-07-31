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

	// Run data migrations
	if err := runMigrations(database); err != nil {
		return nil, fmt.Errorf("migrations: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// columnExists checks whether a column exists in a table.
func columnExists(db *sql.DB, table, column string) bool {
	var exists int
	err := db.QueryRow(`
		SELECT COUNT(*) FROM sqlite_master
		WHERE type='table' AND name=?
		  AND sql LIKE '% "%%" %'`, table).Scan(&exists)
	if err != nil || exists == 0 {
		// Fallback: try querying pragma_table_info (works as virtual table in modernc.org/sqlite)
		err = db.QueryRow(`SELECT COUNT(*) FROM pragma_table_info(?) WHERE name = ?`, table, column).Scan(&exists)
		return err == nil && exists > 0
	}
	// Fallback for LIKE-based check
	err = db.QueryRow(`SELECT COUNT(*) FROM pragma_table_info(?) WHERE name = ?`, table, column).Scan(&exists)
	return err == nil && exists > 0
}

// runMigrations applies any pending data migrations.
func runMigrations(db *sql.DB) error {
	// Migration: points -> percentage (test_results)
	if columnExists(db, "test_results", "points") {
		log.Println("Migration: converting test_results.points → percentage...")

		// Rename old column
		if _, err := db.Exec(`ALTER TABLE test_results RENAME COLUMN "points" TO "percentage"`); err != nil {
			return fmt.Errorf("rename points column: %w", err)
		}

		// Convert historical data using test number divisors.
		// Test numbers 1,2,4,5 had divisor 60; tests 3,6 had divisor 30.
		// Tests outside 1-6 are left unconverted (null). Out-of-range values
		// are stored as-is (not clamped) per spec requirement.
		res, err := db.Exec(`
			UPDATE test_results SET percentage = CASE
				WHEN percentage IS NULL THEN NULL
				WHEN (SELECT t.running_number FROM tests t
				        JOIN test_registrations tr ON tr.test_id = t.id
				        WHERE tr.id = test_results.test_registration_id) IN (1,2,4,5)
			      THEN percentage / 60.0 * 100
				WHEN (SELECT t.running_number FROM tests t
				        JOIN test_registrations tr ON tr.test_id = t.id
				        WHERE tr.id = test_results.test_registration_id) IN (3,6)
			      THEN percentage / 30.0 * 100
				ELSE NULL
			END
			WHERE percentage IS NOT NULL`)
		if err != nil {
			return fmt.Errorf("convert points to percentage: %w", err)
		}

		converted, _ := res.RowsAffected()
		log.Printf("Migration: converted %d test result rows from points to percentage", converted)

		// Report rows that were left unconverted or have out-of-range values
		var unconvertedIDs []int64
		rows, err := db.Query(`
			SELECT tr.id FROM test_results tr
			JOIN test_registrations reg ON reg.id = tr.test_registration_id
			JOIN tests t ON t.id = reg.test_id
			WHERE tr.percentage IS NULL OR tr.percentage < 0 OR tr.percentage > 100`)
		if err == nil {
			defer rows.Close()
			for rows.Next() {
				var id int64
				if err := rows.Scan(&id); err == nil {
					unconvertedIDs = append(unconvertedIDs, id)
				}
			}
		}
		if len(unconvertedIDs) > 0 {
			log.Printf("Migration WARNING: %d test result(s) left unconverted (test number outside 1-6 or value out of 0-100 range): IDs %v",
				len(unconvertedIDs), unconvertedIDs)
		}

		log.Println("Migration: points → percentage conversion complete")
	}

	return nil
}
