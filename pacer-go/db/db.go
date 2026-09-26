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

	// Apply schema (creates tables IF NOT EXISTS - won't alter existing ones)
	if _, err := database.Exec(schemaSQL); err != nil {
		return nil, fmt.Errorf("apply schema: %w", err)
	}

	// Run migrations
	if err := migratePointsToScore(database); err != nil {
		return nil, fmt.Errorf("migrate: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToScore converts the old integer points column to a percentage score.
// Tests 1,2,4,5 had divisor 60; tests 3,6 had divisor 30.
func migratePointsToScore(db *sql.DB) error {
	// Check if migration already applied (flag table might not exist yet on fresh db)
	var migrationTableExists bool
	err := db.QueryRow(`SELECT COUNT(*) > 0 FROM sqlite_master WHERE type='table' AND name='_migration_points_to_score'`).Scan(&migrationTableExists)
	if err != nil {
		// Table doesn't exist in SQLite master, try inserting directly
	} else if migrationTableExists {
		var count int
		err = db.QueryRow(`SELECT COUNT(*) FROM _migration_points_to_score WHERE applied = 1`).Scan(&count)
		if err == nil && count > 0 {
			log.Println("Migration points→score already applied, skipping.")
			return nil
		}
	}

	// Check if old 'points' column exists (table info check)
	// If schema was just created fresh, test_results will have 'score' already
	var colExists int
	err = db.QueryRow(`
		SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'
	`).Scan(&colExists)
	if err != nil || colExists == 0 {
		// No points column to migrate; ensure migration flag is set
		db.Exec(`INSERT OR IGNORE INTO _migration_points_to_score (applied) VALUES (1)`)
		log.Println("No 'points' column found in test_results, nothing to migrate.")
		return nil
	}

	log.Println("Migrating points → score...")

	// Collect conversion data: result_id -> score
	type conversion struct {
		resultID int64
		score    float64
	}
	conversions := make([]conversion, 0)
	warnings := []string{}
	skipped := 0

	// Query all test_results that have a non-null points value
	rows, err := db.Query(`
		SELECT tr.ID as reg_id,
		       res.id as result_id,
		       t.running_number,
		       res.points
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL
	`)
	if err != nil {
		return fmt.Errorf("query results: %w", err)
	}
	defer rows.Close()

	for rows.Next() {
		var regID, resultID int64
		var runningNumber int
		var points int
		if err := rows.Scan(&regID, &resultID, &runningNumber, &points); err != nil {
			return fmt.Errorf("scan row: %w", err)
		}

		// Get divisor based on running number
		var divisor float64
		switch runningNumber {
		case 1, 2, 4, 5:
			divisor = 60
		case 3, 6:
			divisor = 30
		default:
			// Unknown test number - skip and warn (leave as NULL score)
			warnings = append(warnings, fmt.Sprintf("result_id=%d (reg_id=%d): test running_number=%d has no known divisor, left unconverted", resultID, regID, runningNumber))
			skipped++
			continue
		}

		// Convert: points / divisor * 100
		score := float64(points) / divisor * 100.0

		conversions = append(conversions, conversion{resultID: resultID, score: score})

		// Warn about out-of-range values (data quality issue) - do NOT skip these
		if score < 0 || score > 100 {
			warnings = append(warnings, fmt.Sprintf("result_id=%d (reg_id=%d): converted score %.2f is outside 0-100; possible data quality issue", resultID, regID, score))
		}
	}

	if len(warnings) > 0 {
		for _, w := range warnings {
			log.Printf("MIGRATION WARNING: %s", w)
		}
	}

	log.Printf("Migration complete: %d converted, %d skipped.", len(conversions), skipped)

	// Build a temp table to hold the score conversions so we can join them during rebuild
	_, err = db.Exec(`CREATE TEMP TABLE IF NOT EXISTS _score_conversions (result_id INTEGER PRIMARY KEY, new_score REAL)`)
	if err != nil {
		return fmt.Errorf("create temp conversion table: %w", err)
	}
	db.Exec(`DELETE FROM _score_conversions`)

	for _, c := range conversions {
		_, err = db.Exec(`INSERT OR REPLACE INTO _score_conversions (result_id, new_score) VALUES (?, ?)`, c.resultID, c.score)
		if err != nil {
			return fmt.Errorf("insert conversion: %w", err)
		}
	}

	// Drop old table and create new one with score REAL column
	db.Exec(`PRAGMA foreign_keys = 0`) // Temporarily disable FK checks during table rebuild

	_, err = db.Exec(`CREATE TABLE test_results_new (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
		attended INTEGER NOT NULL DEFAULT 0,
		score REAL,
		passed INTEGER,
		notes TEXT NOT NULL DEFAULT '',
		recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
		recorded_by_id INTEGER NOT NULL REFERENCES users(id)
	)`)
	if err != nil {
		return fmt.Errorf("create new table: %w", err)
	}

	_, err = db.Exec(`
		INSERT INTO test_results_new (id, test_registration_id, attended, score, passed, notes, recorded_at, recorded_by_id)
		SELECT tr.id, tr.test_registration_id, tr.attended, sc.new_score, tr.passed, tr.notes, tr.recorded_at, tr.recorded_by_id
		FROM test_results tr
		LEFT JOIN _score_conversions sc ON sc.result_id = tr.id
	`)
	if err != nil {
		return fmt.Errorf("copy data: %w", err)
	}

	db.Exec(`DROP TABLE test_results`)
	db.Exec(`ALTER TABLE test_results_new RENAME TO test_results`)

	// Clean up temp table
	db.Exec(`DROP TABLE IF EXISTS _score_conversions`)

	// Re-enable FK checks
	db.Exec(`PRAGMA foreign_keys = 1`)

	// Mark migration as applied
	db.Exec(`INSERT OR IGNORE INTO _migration_points_to_score (applied) VALUES (1)`)

	return nil
}
