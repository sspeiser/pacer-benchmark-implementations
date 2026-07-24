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
		return nil, fmt.Errorf("migrate test results to percentage: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// testScaleByRunningNumber maps a test's position within its course (1-indexed)
// to the point scale it used to be graded out of, before scores were stored as
// percentages directly.
var testScaleByRunningNumber = map[int]float64{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// migratePointsToPercentage is a one-time, idempotent migration from the old
// test_results.points (raw points on a per-test scale) to score_percentage
// (0-100, scale-independent). It only acts on databases still carrying the old
// "points" column; once migrated (or on a freshly created database, which never
// has "points"), it is a no-op.
func migratePointsToPercentage(database *sql.DB) error {
	hasPoints, err := columnExists(database, "test_results", "points")
	if err != nil {
		return fmt.Errorf("check points column: %w", err)
	}
	if !hasPoints {
		return nil
	}

	hasScorePercentage, err := columnExists(database, "test_results", "score_percentage")
	if err != nil {
		return fmt.Errorf("check score_percentage column: %w", err)
	}
	if !hasScorePercentage {
		if _, err := database.Exec(`ALTER TABLE test_results ADD COLUMN score_percentage REAL`); err != nil {
			return fmt.Errorf("add score_percentage column: %w", err)
		}
	}

	rows, err := database.Query(`
		SELECT res.id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
	`)
	if err != nil {
		return fmt.Errorf("load results to migrate: %w", err)
	}
	type resultRow struct {
		id            int64
		points        sql.NullInt64
		runningNumber int
	}
	var toMigrate []resultRow
	for rows.Next() {
		var rr resultRow
		if err := rows.Scan(&rr.id, &rr.points, &rr.runningNumber); err != nil {
			rows.Close()
			return fmt.Errorf("scan result to migrate: %w", err)
		}
		toMigrate = append(toMigrate, rr)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()

	for _, rr := range toMigrate {
		if !rr.points.Valid {
			continue
		}
		divisor, known := testScaleByRunningNumber[rr.runningNumber]
		if !known {
			log.Printf("WARNING: test_results.id=%d has no known point scale for test running_number=%d; leaving points value %d unconverted in score_percentage — review by hand", rr.id, rr.runningNumber, rr.points.Int64)
			if _, err := database.Exec(`UPDATE test_results SET score_percentage = ? WHERE id = ?`, float64(rr.points.Int64), rr.id); err != nil {
				return fmt.Errorf("store unconverted score for result %d: %w", rr.id, err)
			}
			continue
		}

		pct := float64(rr.points.Int64) / divisor * 100.0
		if pct < 0 || pct > 100 {
			log.Printf("WARNING: test_results.id=%d converts to %.4f%%, outside the 0-100 range; stored as computed — review by hand", rr.id, pct)
		}
		if _, err := database.Exec(`UPDATE test_results SET score_percentage = ? WHERE id = ?`, pct, rr.id); err != nil {
			return fmt.Errorf("store converted score for result %d: %w", rr.id, err)
		}
	}

	if _, err := database.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return fmt.Errorf("drop points column: %w", err)
	}

	log.Printf("Migrated %d test result(s) from points to percentage", len(toMigrate))
	return nil
}

func columnExists(database *sql.DB, table, column string) (bool, error) {
	rows, err := database.Query(fmt.Sprintf(`PRAGMA table_info(%s)`, table))
	if err != nil {
		return false, err
	}
	defer rows.Close()

	for rows.Next() {
		var cid, notnull, pk int
		var name, ctype string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			return false, err
		}
		if name == column {
			return true, nil
		}
	}
	return false, rows.Err()
}
