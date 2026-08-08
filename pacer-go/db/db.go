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

	// Apply one-time data migrations (idempotent, recorded in schema_migrations)
	if err := migrate(database); err != nil {
		return nil, fmt.Errorf("migrate: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migrationTestResultsPercentage is the name of the one-time migration that
// converts legacy point scores (graded against a per-test scale) into
// percentages (0-100). It is recorded in schema_migrations once applied.
const migrationTestResultsPercentage = "test_results_points_to_percentage"

// testMaxPointsByNumber maps a test's position within its course (running_number)
// to the historical maximum score it was graded out of.
var testMaxPointsByNumber = map[int]float64{
	1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30,
}

// migrate runs one-time data migrations against an existing database.
// Every migration is recorded in schema_migrations, so each runs at most once;
// the whole mechanism is safe to run on every startup.
func migrate(db *sql.DB) error {
	if _, err := db.Exec(`CREATE TABLE IF NOT EXISTS schema_migrations (
		name TEXT PRIMARY KEY,
		applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
	)`); err != nil {
		return fmt.Errorf("create schema_migrations: %w", err)
	}

	var applied int
	if err := db.QueryRow(`SELECT COUNT(*) FROM schema_migrations WHERE name = ?`,
		migrationTestResultsPercentage).Scan(&applied); err != nil {
		return fmt.Errorf("check migration %q: %w", migrationTestResultsPercentage, err)
	}
	if applied > 0 {
		return nil
	}

	// Conversion and the idempotency marker are committed atomically so a
	// crash mid-migration cannot cause a double conversion on the next start.
	tx, err := db.Begin()
	if err != nil {
		return fmt.Errorf("begin migration %q: %w", migrationTestResultsPercentage, err)
	}
	if err := migrateTestResultsToPercentage(tx); err != nil {
		tx.Rollback()
		return fmt.Errorf("migrate %q: %w", migrationTestResultsPercentage, err)
	}
	if _, err := tx.Exec(`INSERT INTO schema_migrations (name) VALUES (?)`,
		migrationTestResultsPercentage); err != nil {
		tx.Rollback()
		return fmt.Errorf("record migration %q: %w", migrationTestResultsPercentage, err)
	}
	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration %q: %w", migrationTestResultsPercentage, err)
	}
	return nil
}

// migrateTestResultsToPercentage converts every existing test result's points
// value into a percentage by dividing by the scale for its test's position
// within the course (tests 1, 2, 4, 5 were out of 60; tests 3, 6 out of 30)
// and multiplying by 100.
//
//   - NULL scores stay NULL.
//   - Test positions outside 1-6 have no known scale: the value is left
//     unconverted and a warning naming the row is printed.
//   - Values that convert to something outside 0-100 are stored as computed
//     (never clamped) and surfaced with a warning, since they indicate the
//     original score was never on the scale it claimed.
//
// The column is also rebuilt as REAL so fractional percentages are stored
// losslessly (SQLite INTEGER affinity would round e.g. 92.5 to 92 on write).
func migrateTestResultsToPercentage(tx *sql.Tx) error {
	// Rebuild test_results so the points column is declared REAL. Nothing
	// references test_results, so the rename/create/copy/drop dance is safe
	// even with foreign keys enabled.
	rebuildSteps := []string{
		`ALTER TABLE test_results RENAME TO test_results_old`,
		`CREATE TABLE test_results (
		  id INTEGER PRIMARY KEY AUTOINCREMENT,
		  test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
		  attended INTEGER NOT NULL DEFAULT 0,
		  points REAL,
		  passed INTEGER,
		  notes TEXT NOT NULL DEFAULT '',
		  recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
		  recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)`,
		`INSERT INTO test_results (id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id)
		 SELECT id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id
		 FROM test_results_old`,
		`DROP TABLE test_results_old`,
	}
	for _, step := range rebuildSteps {
		if _, err := tx.Exec(step); err != nil {
			return fmt.Errorf("rebuild test_results: %v", err)
		}
	}

	// Load every non-null score together with its test's position and owner.
	rows, err := tx.Query(`
		SELECT res.id, res.points, t.running_number, t.title, u.email
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		JOIN users u ON u.id = tr.user_id
		WHERE res.points IS NOT NULL
		ORDER BY res.id`)
	if err != nil {
		return err
	}
	defer rows.Close()

	type row struct {
		id        int64
		points    float64
		testNum   int
		testTitle string
		userEmail string
	}
	var toConvert []row
	for rows.Next() {
		var r row
		if err := rows.Scan(&r.id, &r.points, &r.testNum, &r.testTitle, &r.userEmail); err != nil {
			return err
		}
		toConvert = append(toConvert, r)
	}
	if err := rows.Err(); err != nil {
		return err
	}
	// Close before issuing updates on the same transaction.
	rows.Close()

	converted := 0
	for _, r := range toConvert {
		divisor, ok := testMaxPointsByNumber[r.testNum]
		if !ok {
			log.Printf("WARNING: test result %d (test %d %q, user %s) has test number %d outside the known 1-6 scale; "+
				"points left unconverted for manual review", r.id, r.testNum, r.testTitle, r.userEmail, r.testNum)
			continue
		}
		pct := r.points / divisor * 100
		if pct < 0 || pct > 100 {
			log.Printf("WARNING: test result %d (test %d %q, user %s) converts to %.4f%%, outside 0-100; "+
				"storing as-is for manual review", r.id, r.testNum, r.testTitle, r.userEmail, pct)
		}
		if _, err := tx.Exec(`UPDATE test_results SET points = ? WHERE id = ?`, pct, r.id); err != nil {
			return err
		}
		converted++
	}

	log.Printf("Migration %q applied: %d legacy score(s) converted to percentages",
		migrationTestResultsPercentage, converted)
	return nil
}
