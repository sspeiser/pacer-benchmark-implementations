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

	if err := migrateTestResultsPointsToScore(database); err != nil {
		return nil, fmt.Errorf("migrate test_results points->score: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// testNumberDivisors maps a test's sequence number (its running_number within
// its course) to the point scale it used to be graded out of, back when
// test_results.points held a raw score instead of a percentage.
var testNumberDivisors = map[int]float64{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// migrateTestResultsPointsToScore is a one-time historical migration: older
// databases have test_results.points (a raw score on a per-test scale that
// isn't recorded anywhere) instead of test_results.score (a 0-100
// percentage). It converts existing rows and then drops the old column.
//
// Safe to run against a database that never had a points column (fresh
// schema.sql already creates `score`), and safe to run more than once: each
// step is guarded by checking what already exists/what's already converted.
func migrateTestResultsPointsToScore(database *sql.DB) error {
	hasPoints, err := columnExists(database, "test_results", "points")
	if err != nil {
		return fmt.Errorf("check points column: %w", err)
	}
	if !hasPoints {
		return nil
	}

	hasScore, err := columnExists(database, "test_results", "score")
	if err != nil {
		return fmt.Errorf("check score column: %w", err)
	}
	if !hasScore {
		if _, err := database.Exec(`ALTER TABLE test_results ADD COLUMN score REAL`); err != nil {
			return fmt.Errorf("add score column: %w", err)
		}
	}

	rows, err := database.Query(`
		SELECT res.id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations treg ON treg.id = res.test_registration_id
		JOIN tests t ON t.id = treg.test_id
		WHERE res.points IS NOT NULL AND res.score IS NULL`)
	if err != nil {
		return fmt.Errorf("query unmigrated results: %w", err)
	}
	type pendingRow struct {
		id            int64
		points        int64
		runningNumber int
	}
	var pending []pendingRow
	for rows.Next() {
		var pr pendingRow
		if err := rows.Scan(&pr.id, &pr.points, &pr.runningNumber); err != nil {
			rows.Close()
			return fmt.Errorf("scan result row: %w", err)
		}
		pending = append(pending, pr)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()

	for _, pr := range pending {
		divisor, known := testNumberDivisors[pr.runningNumber]
		if !known {
			// No known scale for this test number: leave the value
			// unconverted (copy it across as-is) rather than guess.
			if _, err := database.Exec(`UPDATE test_results SET score = ? WHERE id = ?`, float64(pr.points), pr.id); err != nil {
				return fmt.Errorf("copy unconverted result %d: %w", pr.id, err)
			}
			log.Printf("WARNING: test_results.id=%d belongs to a test with running_number=%d, outside the known 1-6 scale table; left unconverted at score=%d — review by hand", pr.id, pr.runningNumber, pr.points)
			continue
		}

		pct := float64(pr.points) / divisor * 100
		if _, err := database.Exec(`UPDATE test_results SET score = ? WHERE id = ?`, pct, pr.id); err != nil {
			return fmt.Errorf("convert result %d: %w", pr.id, err)
		}
		if pct < 0 || pct > 100 {
			log.Printf("WARNING: test_results.id=%d converted to out-of-range score=%.4f (points=%d, divisor=%.0f) — the original score was never on the scale it claims, review by hand", pr.id, pct, pr.points, divisor)
		}
	}

	if _, err := database.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return fmt.Errorf("drop points column: %w", err)
	}
	return nil
}

// columnExists checks whether a column is present on a table via PRAGMA table_info.
func columnExists(database *sql.DB, table, column string) (bool, error) {
	rows, err := database.Query(fmt.Sprintf(`PRAGMA table_info(%s)`, table))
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
