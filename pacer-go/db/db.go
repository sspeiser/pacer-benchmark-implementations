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

	if err := migratePointsToPercentage(database); err != nil {
		return nil, fmt.Errorf("migrate points to percentage: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

func migratePointsToPercentage(db *sql.DB) error {
	// Check if we need to migrate (if points column exists and percentage does not)
	rows, err := db.Query("PRAGMA table_info(test_results)")
	if err != nil {
		return err
	}
	defer rows.Close()

	var hasPoints, hasPercentage bool
	for rows.Next() {
		var cid int
		var name string
		var dtype string
		var notnull int
		var dflt interface{}
		var pk int
		if err := rows.Scan(&cid, &name, &dtype, &notnull, &dflt, &pk); err != nil {
			return err
		}
		if name == "points" {
			hasPoints = true
		}
		if name == "percentage" {
			hasPercentage = true
		}
	}

	if !hasPoints {
		// Already migrated or points never existed
		return nil
	}

	if !hasPercentage {
		_, err := db.Exec("ALTER TABLE test_results ADD COLUMN percentage REAL")
		if err != nil {
			return fmt.Errorf("adding percentage column: %w", err)
		}
	}

	// Migrate values
	resRows, err := db.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations reg ON tr.test_registration_id = reg.id
		JOIN tests t ON reg.test_id = t.id`)
	if err != nil {
		return fmt.Errorf("querying results for migration: %w", err)
	}
	defer resRows.Close()

	for resRows.Next() {
		var id int64
		var points sql.NullInt64
		var runningNumber int
		if err := resRows.Scan(&id, &points, &runningNumber); err != nil {
			return err
		}

		if !points.Valid {
			continue
		}

		divisor := 0
		switch runningNumber {
		case 1, 2, 4, 5:
			divisor = 60
		case 3, 6:
			divisor = 30
		}

		var percentage float64
		if divisor > 0 {
			percentage = float64(points.Int64) / float64(divisor) * 100
		} else {
			percentage = float64(points.Int64)
			log.Printf("Warning: test result %d has unknown scale (test #%d), leaving unconverted", id, runningNumber)
		}

		_, err := db.Exec("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, id)
		if err != nil {
			return fmt.Errorf("updating percentage for result %d: %w", id, err)
		}
	}

	// Remove old points column (SQLite 3.35.0+)
	_, err = db.Exec("ALTER TABLE test_results DROP COLUMN points")
	if err != nil {
		return fmt.Errorf("dropping points column: %w", err)
	}

	return nil
}
