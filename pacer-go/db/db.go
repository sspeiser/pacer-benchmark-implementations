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

	if err := migrateScore(database); err != nil {
		return nil, fmt.Errorf("migrate score: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migrateScore performs the one-time "points → percentage" migration.
//
// Historically a test result stored a bare integer "points" value whose scale
// depended on which test it belonged to: tests 1, 2, 4 and 5 were graded out of
// 60 points and tests 3 and 6 out of 30. This converts every existing result to
// a stored percentage (0-100) held in the new `score` column, so a score no
// longer depends on an external per-test scale.
//
// The migration is gated on the presence of the `score` column, which makes it
// idempotent and safe to run on a database that already holds results in either
// the old (points) or new (score) shape.
func migrateScore(database *sql.DB) error {
	// Does test_results already have a `score` column?
	hasScore := false
	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return err
	}
	for rows.Next() {
		var cid int
		var name, ctype string
		var notnull, pk int
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			rows.Close()
			return err
		}
		if name == "score" {
			hasScore = true
		}
	}
	rows.Close()

	if hasScore {
		// Already migrated (or a fresh database created from the current
		// schema). Nothing to do.
		return nil
	}

	if _, err := database.Exec(`ALTER TABLE test_results ADD COLUMN score REAL`); err != nil {
		return err
	}

	// Convert every existing result. The divisor is the test's scale, reached
	// through the result's registration → test relationship.
	resRows, err := database.Query(`
		SELECT res.id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL`)
	if err != nil {
		return err
	}
	type pending struct {
		id    int64
		score float64
	}
	var updates []pending
	for resRows.Next() {
		var id int64
		var points int
		var runningNumber int
		if err := resRows.Scan(&id, &points, &runningNumber); err != nil {
			resRows.Close()
			return err
		}
		divisor, ok := scoreDivisor(runningNumber)
		if !ok {
			// Test number outside the known 1-6 range: no known scale, so
			// leave it unconverted and surface it for review by hand.
			log.Printf("WARNING: test_results.id=%d has test number %d, "+
				"outside the known 1-6 range; leaving points=%d unconverted for manual review",
				id, runningNumber, points)
			continue
		}
		score := float64(points) * 100.0 / float64(divisor)
		if score < 0 || score > 100 {
			// Do not clamp: a value off the scale is a genuine data-quality
			// problem. Store what the formula produces and surface it.
			log.Printf("WARNING: test_results.id=%d converts to %g%% "+
				"(points=%d, test number %d), outside the valid 0-100 range; "+
				"storing unclamped for manual review", id, score, points, runningNumber)
		}
		updates = append(updates, pending{id: id, score: score})
	}
	if err := resRows.Err(); err != nil {
		resRows.Close()
		return err
	}
	resRows.Close()

	for _, u := range updates {
		if _, err := database.Exec(`UPDATE test_results SET score = ? WHERE id = ?`, u.score, u.id); err != nil {
			return err
		}
	}
	return nil
}

// scoreDivisor returns the historical points scale for a test's sequence
// number, and whether that number has a known scale.
func scoreDivisor(runningNumber int) (int, bool) {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60, true
	case 3, 6:
		return 30, true
	default:
		return 0, false
	}
}
