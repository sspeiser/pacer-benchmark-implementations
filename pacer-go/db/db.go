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

	// Apply one-time data migrations against pre-existing data.
	if err := migratePointsToPercent(database); err != nil {
		return nil, fmt.Errorf("migrate points to percent: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToPercent is the one-time historical migration that converts the
// legacy unscaled `points` value on each test result into a 0-100 percentage.
//
// The divisor is the grading scale for the test's position within its course
// (running_number): tests 1, 2, 4, 5 were out of 60; tests 3 and 6 out of 30.
//
// Idempotency: the presence of the legacy `points` column is the migration's own
// marker. As long as it exists we (re)compute `score_percent` deterministically
// from it, then drop it. A fresh database never has the column, so this is a
// no-op there. Re-running before the drop recomputes the same values.
func migratePointsToPercent(database *sql.DB) error {
	hasPoints, err := columnExists(database, "test_results", "points")
	if err != nil {
		return err
	}
	if !hasPoints {
		// Already migrated (or fresh schema): nothing to do.
		return nil
	}

	hasScore, err := columnExists(database, "test_results", "score_percent")
	if err != nil {
		return err
	}
	if !hasScore {
		if _, err := database.Exec(`ALTER TABLE test_results ADD COLUMN score_percent REAL`); err != nil {
			return err
		}
	}

	// Divisor per test running_number. Anything outside 1-6 has no known scale.
	divisors := map[int]float64{1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

	rows, err := database.Query(`
		SELECT res.id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL`)
	if err != nil {
		return err
	}
	type conv struct {
		id      int64
		percent float64
	}
	var toStore []conv
	var unmapped []int64  // result ids whose test number is outside 1-6
	var outOfRange []int64 // result ids whose converted percentage is outside 0-100
	for rows.Next() {
		var id int64
		var points int64
		var runningNumber int
		if err := rows.Scan(&id, &points, &runningNumber); err != nil {
			rows.Close()
			return err
		}
		divisor, ok := divisors[runningNumber]
		if !ok {
			// No known scale — leave unconverted for review by hand.
			unmapped = append(unmapped, id)
			continue
		}
		percent := float64(points) / divisor * 100
		if percent < 0 || percent > 100 {
			// Genuine data-quality problem: store as computed, do not clamp.
			outOfRange = append(outOfRange, id)
		}
		toStore = append(toStore, conv{id: id, percent: percent})
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()

	for _, c := range toStore {
		if _, err := database.Exec(`UPDATE test_results SET score_percent = ? WHERE id = ?`, c.percent, c.id); err != nil {
			return err
		}
	}

	if len(unmapped) > 0 {
		log.Printf("WARNING: %d test result(s) have a test number outside 1-6 and no known scale; left unconverted for manual review (test_result ids: %v)", len(unmapped), unmapped)
	}
	if len(outOfRange) > 0 {
		log.Printf("WARNING: %d test result(s) converted to a percentage outside 0-100; stored unclamped for manual review (test_result ids: %v)", len(outOfRange), outOfRange)
	}

	// Drop the legacy column so this migration becomes a no-op on future runs.
	if _, err := database.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return err
	}

	log.Printf("Migration: converted %d test result points value(s) to percentages", len(toStore))
	return nil
}

// columnExists reports whether the given table has a column of the given name.
func columnExists(database *sql.DB, table, column string) (bool, error) {
	rows, err := database.Query(fmt.Sprintf("PRAGMA table_info(%s)", table))
	if err != nil {
		return false, err
	}
	defer rows.Close()
	for rows.Next() {
		var cid int
		var name, ctype string
		var notNull, pk int
		var dfltValue sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notNull, &dfltValue, &pk); err != nil {
			return false, err
		}
		if name == column {
			return true, nil
		}
	}
	return false, rows.Err()
}
