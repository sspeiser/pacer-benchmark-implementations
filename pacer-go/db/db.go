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

	if err := migrateTestResultsToPercentage(database); err != nil {
		return nil, fmt.Errorf("migrate test_results to percentage: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// testScoreDivisor returns the historical points scale for a test's
// sequence number (its running_number within its course), or 0 if the
// scale is unknown.
func testScoreDivisor(runningNumber int) float64 {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return 0
	}
}

// migrateTestResultsToPercentage converts historical test_results.points
// (an unscaled integer whose meaning depended on tribal knowledge of each
// test's maximum) into test_results.score, a 0-100 percentage. It is safe
// to run against a database that already holds results in the old shape
// (the normal case, not an edge case) and safe to run repeatedly - once
// "score" exists it is treated as already migrated and this is a no-op.
func migrateTestResultsToPercentage(database *sql.DB) error {
	cols, err := tableColumns(database, "test_results")
	if err != nil {
		return err
	}
	if cols["score"] {
		// Already migrated (or a fresh schema that never had "points").
		return nil
	}
	if !cols["points"] {
		// Nothing to migrate and no legacy column either; unexpected but
		// not fatal.
		return nil
	}

	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	if _, err := tx.Exec(`ALTER TABLE test_results ADD COLUMN score REAL`); err != nil {
		return err
	}

	rows, err := tx.Query(`
		SELECT res.id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations treg ON treg.id = res.test_registration_id
		JOIN tests t ON t.id = treg.test_id`)
	if err != nil {
		return err
	}

	type pendingScore struct {
		id    int64
		score float64
	}
	var toUpdate []pendingScore
	for rows.Next() {
		var id int64
		var points sql.NullInt64
		var runningNumber int
		if err := rows.Scan(&id, &points, &runningNumber); err != nil {
			rows.Close()
			return err
		}
		if !points.Valid {
			// No recorded score; stays null - the migration does not invent one.
			continue
		}
		divisor := testScoreDivisor(runningNumber)
		if divisor == 0 {
			log.Printf("WARNING: test_results.id=%d references test #%d, which has no known points scale (1-6); leaving its score unconverted (%d) for manual review", id, runningNumber, points.Int64)
			toUpdate = append(toUpdate, pendingScore{id: id, score: float64(points.Int64)})
			continue
		}
		score := float64(points.Int64) / divisor * 100
		if score < 0 || score > 100 {
			log.Printf("WARNING: test_results.id=%d (test #%d, points=%d) converts to out-of-range score %.4f; storing as-is for manual review", id, runningNumber, points.Int64, score)
		}
		toUpdate = append(toUpdate, pendingScore{id: id, score: score})
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()

	for _, p := range toUpdate {
		if _, err := tx.Exec(`UPDATE test_results SET score = ? WHERE id = ?`, p.score, p.id); err != nil {
			return err
		}
	}

	if _, err := tx.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return err
	}

	return tx.Commit()
}

// tableColumns returns the set of column names for a table.
func tableColumns(database *sql.DB, table string) (map[string]bool, error) {
	rows, err := database.Query(fmt.Sprintf(`PRAGMA table_info(%s)`, table))
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	cols := make(map[string]bool)
	for rows.Next() {
		var cid int
		var name, ctype string
		var notnull, pk int
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			return nil, err
		}
		cols[name] = true
	}
	return cols, rows.Err()
}
