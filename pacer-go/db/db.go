package db

import (
	"database/sql"
	_ "embed"
	"fmt"
	"log"
	"time"

	_ "modernc.org/sqlite"
)

// testScaleDivisors maps a test's running_number to the points divisor used
// before the percentage migration. Tests outside 1–6 have no known scale.
var testScaleDivisors = map[int]float64{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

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

	// Ensure percentage column exists (migration from points). If the table
	// already has the column we added on a previous run this is a no-op.
	if _, err := database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
		// "duplicate column" means it's already present — nothing to do.
		log.Println("migration: percentage column already exists")
	}

	// Convert existing points values to percentages (idempotent).
	if _, err := database.Exec(`CREATE TABLE IF NOT EXISTS __pacer_migrations (__v INTEGER)`); err != nil {
		return nil, fmt.Errorf("create migration marker: %w", err)
	}
	var done int
	if err := database.QueryRow(`SELECT COUNT(*) FROM __pacer_migrations`).Scan(&done); err != nil || done == 0 {
		migrated, warnRows := migratePointsToPercentage(database)
		log.Printf("migration: converted %d test-results; %s", migrated, warnRows)
		database.Exec(`INSERT INTO __pacer_migrations (__v) VALUES (1)`)
	}

	// Ensure identity columns exist on course_runs (idempotent).
	for _, col := range []string{
		"semester TEXT", "study_program TEXT", "course_level TEXT",
		`status TEXT NOT NULL DEFAULT 'active'`,
		"instructor_id INTEGER REFERENCES users(id)",
	} {
		if _, err2 := database.Exec(`ALTER TABLE course_runs ADD COLUMN ` + col); err2 != nil {
			log.Println("migration: identity columns already present on course_runs")
		}
	}

	// Migrate status for pre-existing runs if this migration hasn't run yet.
	var doneId bool
	if err := database.QueryRow(`SELECT COUNT(*) FROM __pacer_migrations WHERE __v = 2`).Scan(new(int)); err == nil {
		// Already migrated in a previous startup; nothing to do.
		doneId = true
	}
	if !doneId {
		now := time.Now().Format("2006-01-02")
		dbExec(database, `UPDATE course_runs SET status = 'completed' WHERE end_date IS NOT NULL AND end_date < ? AND status = 'active'`, now)
		dbExec(database, `UPDATE course_runs SET status = 'active'   WHERE end_date IS NULL OR end_date >= ?`, now)

		// Marker this migration has run.
		if _, err := database.Exec(`INSERT INTO __pacer_migrations (__v) VALUES (2)`); err != nil {
			// Already inserted — idempotent safety (rare).
			log.Println("migration: identity status already migrated")
		}
	}


	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToPercentage converts rows that still have a points value but no
// percentage. It uses the test's running_number to pick the divisor; for test
// numbers outside 1-6 the row is left unconverted and reported in warnings.
func migratePointsToPercentage(db *sql.DB) (migrated int, warn string) {
	// Find results that have points but no percentage yet.
	rows, err := db.Query(`
		SELECT tr.test_registration_id, t.running_number, tr.points
		FROM test_results tr
		JOIN test_registrations tre ON tre.id = tr.test_registration_id
		JOIN tests t ON t.id = tre.test_id
		WHERE tr.points IS NOT NULL AND tr.percentage IS NULL`)
	if err != nil {
		return 0, fmt.Sprintf("query: %v", err)
	}
	defer rows.Close()

	var warned []string
	for rows.Next() {
		var regID int64
		var testNum int
		var points float64
		if err := rows.Scan(&regID, &testNum, &points); err != nil {
			continue
		}
		divisor, ok := testScaleDivisors[testNum]
		if !ok {
			warned = append(warned, fmt.Sprintf("test_registration_id=%d (test #%d) — no known scale", regID, testNum))
			continue
		}
		pct := points / divisor * 100
		db.Exec(`UPDATE test_results SET percentage = ? WHERE test_registration_id = ?`, pct, regID)
		migrated++
	}
	if len(warned) > 0 {
		warn = fmt.Sprintf("unmigrated (%d): %s", len(warned), fmt.Sprint(warned))
	}
	return migrated, warn
}

// dbExec is a helper that runs an SQL statement and ignores errors.
func dbExec(db *sql.DB, query string, args ...any) {
	if _, err := db.Exec(query, args...); err != nil {
		log.Println("migration:", err)
	}
}

