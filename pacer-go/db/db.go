package db

import (
	"database/sql"
	_ "embed"
	"fmt"
	"log"
	"strings"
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

	database.SetMaxOpenConns(10)

	// Migrate course_runs to add identity columns and status.
	if err := migrateCourseRuns(database); err != nil {
		return nil, fmt.Errorf("migrate course runs: %w", err)
	}

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migrateCourseRuns adds identity columns and status to course_runs if they don't exist.
// It sets Completed on runs whose end_date has passed, Active otherwise.
// Safe to run repeatedly — idempotent.
func migrateCourseRuns(db *sql.DB) error {
	// Add semester column if missing.
	if _, err := db.Exec(`ALTER TABLE course_runs ADD COLUMN semester TEXT`); err != nil && !isDuplicateColumn(err) {
		return fmt.Errorf("add semester: %w", err)
	}

	// Add study_program column if missing.
	if _, err := db.Exec(`ALTER TABLE course_runs ADD COLUMN study_program TEXT`); err != nil && !isDuplicateColumn(err) {
		return fmt.Errorf("add study_program: %w", err)
	}

	// Add course_level column if missing.
	if _, err := db.Exec(`ALTER TABLE course_runs ADD COLUMN course_level TEXT`); err != nil && !isDuplicateColumn(err) {
		return fmt.Errorf("add course_level: %w", err)
	}

	// Add instructor_id column if missing.
	if _, err := db.Exec(`ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)`); err != nil && !isDuplicateColumn(err) {
		return fmt.Errorf("add instructor_id: %w", err)
	}

	// Add status column if missing — only set non-NULL rows.
	if _, err := db.Exec(`ALTER TABLE course_runs ADD COLUMN status TEXT DEFAULT 'active'`); err != nil && !isDuplicateColumn(err) {
		return fmt.Errorf("add status: %w", err)
	}

	// Set status for existing rows based on whether the offering period has ended.
	berlin, _ := time.LoadLocation("Europe/Berlin")
	today := time.Now().In(berlin).Format("2006-01-02")
	db.Exec(`UPDATE course_runs SET status = CASE WHEN end_date < ? THEN 'completed' ELSE 'active' END
		WHERE status IS NULL OR status = ''`, today)

	return nil
}

// isDuplicateColumn reports whether err means the column already exists.
func isDuplicateColumn(err error) bool {
	return err != nil && strings.Contains(err.Error(), "duplicate")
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

