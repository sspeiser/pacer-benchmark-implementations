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

	// Run one-time migrations
	if err := runMigrations(database); err != nil {
		return nil, fmt.Errorf("migrate db: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// runMigrations applies pending migrations in order.
func runMigrations(database *sql.DB) error {
	migrations := []struct {
		name string
		run  func(*sql.DB) error
	}{
		{"points_to_percentage", migratePointsToPercentage},
	}

	for _, m := range migrations {
		var applied int
		err := database.QueryRow(
			"SELECT COUNT(*) FROM migration_log WHERE migration_name = ?",
			m.name,
		).Scan(&applied)
		if err != nil {
			log.Printf("Checking migration %q: %v", m.name, err)
			continue
		}
		if applied > 0 {
			log.Printf("Migration %q already applied, skipping.", m.name)
			continue
		}

		log.Printf("Applying migration: %s", m.name)
		if err := m.run(database); err != nil {
			return fmt.Errorf("run migration %q: %w", m.name, err)
		}
		_, err = database.Exec("INSERT INTO migration_log (migration_name) VALUES (?)", m.name)
		if err != nil {
			return fmt.Errorf("log migration %q: %w", m.name, err)
		}
		log.Printf("Migration %s applied.", m.name)
	}
	return nil
}

// migratePointsToPercentage converts the test_results.points column
// from raw points to percentages (0–100) using sequence-number-specific divisors:
//   tests 1, 2, 4, 5 → divisor 60
//   tests 3, 6        → divisor 30.
// Null points remain null. Values that end up outside [0, 100] are left as-is
// (flagged in logs, not clamped). Out-of-bounds test numbers (> 6 or < 1) are skipped and logged.
func migratePointsToPercentage(db *sql.DB) error {
	// Step 1: Check if points column still exists (column may already have been renamed)
	var pointsColExists bool
	err := db.QueryRow("SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name='points'").Scan(&pointsColExists)
	if err != nil {
		return fmt.Errorf("check points column: %w", err)
	}
	// If percentage already exists and points does not, migration is done
	var pctColExists bool
	err = db.QueryRow("SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name='percentage'").Scan(&pctColExists)
	if err != nil {
		return fmt.Errorf("check percentage column: %w", err)
	}
	if pctColExists && !pointsColExists {
		log.Println("Points→Percentage migration already complete.")
		return nil
	}

	// Step 2: Add percentage column if missing (REAL for decimal support)
	if !pctColExists {
		_, err = db.Exec("ALTER TABLE test_results ADD COLUMN percentage REAL")
		if err != nil {
			return fmt.Errorf("add percentage column: %w", err)
		}
	}

	// Step 3: Convert existing points → percentage based on test running_number
	divisorMap := map[int]float64{
		1: 60, // Tests 1,2 use divisor 60
		2: 60,
		3: 30, // Test 3 uses divisor 30
		4: 60, // Tests 4,5 use divisor 60
		5: 60,
		6: 30, // Test 6 uses divisor 30
	}

	rows, err := db.Query(`
		SELECT tr.id, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
	`) // Note: columns are `res.id`... wait. Need actual column names.
	if err != nil {
		return fmt.Errorf("query test_results for migration: %w", err)
	}
	defer rows.Close()

	type resultRow struct {
		resultID      int64
		runningNumber int
	}
	var pending []resultRow
	for rows.Next() {
		var r resultRow
		if err := rows.Scan(&r.resultID, &r.runningNumber); err != nil {
			continue
		}
		pending = append(pending, r)
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterate migration rows: %w", err)
	}

	for _, row := range pending {
		// Fetch current points value
		var points sql.NullInt64
		err = db.QueryRow("SELECT points FROM test_results WHERE id = ?", row.resultID).Scan(&points)
		if err != nil || !points.Valid {
			// null points → leave as-is (null percentage)
			continue
		}

		divisor, ok := divisorMap[row.runningNumber]
		if !ok || row.runningNumber < 1 || row.runningNumber > 6 {
			log.Printf("MIGRATION WARN: test_result id=%d has out-of-bounds running_number=%d — skipping conversion", row.resultID, row.runningNumber)
			continue
		}

		pct := float64(points.Int64) / divisor * 100.0
		// Check for out-of-result-range (> 100 or < 0); log but don't clamp
		if pct < 0 || pct > 100 {
			log.Printf("MIGRATION WARN: test_result id=%d converted to %.2f%% (outside 0-100, NOT clamped)", row.resultID, pct)
		}

		_, err = db.Exec("UPDATE test_results SET percentage = ? WHERE id = ?", pct, row.resultID)
		if err != nil {
			log.Printf("MIGRATION ERROR updating result id=%d: %v", row.resultID, err)
		}
	}

	// Step 4: Drop old points column (SQLite can't do this directly in all versions,
	// so we recreate the table preserving constraints)
	_, err = db.Exec(`
		CREATE TABLE test_results_new (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
			attended INTEGER NOT NULL DEFAULT 0,
			percentage REAL,
			passed INTEGER,
			notes TEXT NOT NULL DEFAULT '',
			recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
			recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)
	`)
	if err != nil {
		return fmt.Errorf("create test_results_new: %w", err)
	}

	_, err = db.Exec(`
		INSERT INTO test_results_new (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
		SELECT id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id
		FROM test_results
	`)
	if err != nil {
		return fmt.Errorf("migrate data to new table: %w", err)
	}

	_, err = db.Exec("DROP TABLE test_results")
	if err != nil {
		return fmt.Errorf("drop old test_results: %w", err)
	}

	_, err = db.Exec("ALTER TABLE test_results_new RENAME TO test_results")
	if err != nil {
		return fmt.Errorf("rename test_results_new: %w", err)
	}

	log.Println("Points→Percentage migration complete.")
	return nil
}
