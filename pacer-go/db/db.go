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

	// Run migration from points to percentage if needed.
	migrateTestResults(database)

	// Run migration for course_runs identity attributes if needed.
	migrateCourseRunsIdentity(database)

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// testScoresScale maps test running_number (sequence position 1-6) to its divisor.
var testScoresScale = map[int]int{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// migrateTestResults converts the legacy integer `points` column to a
// float `percentage` column (0–100). It is idempotent — safe to run against
// a database that has already been migrated.
func migrateTestResults(db *sql.DB) {
	// Check whether migration is needed: if `percentage` column exists, we are done.
	var pctExists bool
	err := db.QueryRow(`SELECT COUNT(*) > 0 FROM pragma_table_info('test_results') WHERE name = 'percentage'`).Scan(&pctExists)
	if err != nil {
		log.Printf("WARN: failed to inspect test_results schema: %v", err)
		return
	}
	if pctExists {
		return // already migrated
	}

	// Check whether there is still a `points` column (old shape).
	var pointsExists bool
	err = db.QueryRow(`SELECT COUNT(*) > 0 FROM pragma_table_info('test_results') WHERE name = 'points'`).Scan(&pointsExists)
	if err != nil && pointsExists == false {
		log.Printf("WARN: test_results has neither points nor percentage — schema may have changed")
		return
	}
	if !pointsExists {
		return // no old data to migrate
	}

	// Rename `points` → `percentage` (changes type implicitly).
	_, err = db.Exec(`ALTER TABLE test_results RENAME COLUMN points TO percentage`)
	if err != nil {
		log.Printf("ERROR: could not rename points column: %v", err)
		return
	}

	log.Println("Migrating test_results: converting legacy points → percentage")

	// Convert each row that has a score and whose test's running_number is 1-6.
	// Query joins through test_registration → test to get running_number.
	rows, err := db.Query(`
		SELECT tr.id, res.percentage, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.percentage IS NOT NULL
	`)
	if err != nil {
		log.Printf("ERROR: query for migration failed: %v", err)
		return
	}
	defer rows.Close()

	var converted, warnedUnconvertible, warnedOutOfRange int
	for rows.Next() {
		var id int64
		var pct sql.NullFloat64
		var runningNumber int
		if err := rows.Scan(&id, &pct, &runningNumber); err != nil {
			continue
		}
		if !pct.Valid || pct.Float64 == 0 {
			continue // no score or null — nothing to convert
		}

		divisor, known := testScoresScale[runningNumber]
		if !known || divisor == 0 {
			warnedUnconvertible++
			log.Printf("WARN: test_result id=%d has test running_number=%d (unknown scale) — value %.2f left unconverted", id, runningNumber, pct.Float64)
			continue
		}

		percentage := pct.Float64 / float64(divisor) * 100.0

		if percentage < 0 || percentage > 100 {
			warnedOutOfRange++
			log.Printf("WARN: test_result id=%d converts to %.2f%% (outside 0-100 range) — stored as-is for review", id, percentage)
		}

		_, err := db.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, percentage, id)
		if err != nil {
			log.Printf("ERROR: update failed for test_result id=%d: %v", id, err)
			continue
		}
		converted++
	}

	log.Printf("Migration complete: %d rows converted, %d unconvertible (unknown scale), %d out-of-range",
		converted, warnedUnconvertible, warnedOutOfRange)
}

// migrateCourseRunsIdentity adds identity columns to course_runs and sets status.
// It is idempotent — safe to run against a database that has already been migrated.
func migrateCourseRunsIdentity(db *sql.DB) {
	// Check whether migration is needed: if `semester` column exists, we are done.
	var semesterExists bool
	err := db.QueryRow(`SELECT COUNT(*) > 0 FROM pragma_table_info('course_runs') WHERE name = 'semester'`).Scan(&semesterExists)
	if err != nil {
		log.Printf("WARN: failed to inspect course_runs schema: %v", err)
		return
	}
	if semesterExists {
		return // already migrated
	}

	log.Println("Migrating course_runs: adding identity columns")

	// Add new columns one by one (each idempotent via ALTER TABLE only if not exists)
	columns := []string{
		"ALTER TABLE course_runs ADD COLUMN semester TEXT",
		"ALTER TABLE course_runs ADD COLUMN study_program TEXT",
		"ALTER TABLE course_runs ADD COLUMN course_level TEXT",
		"ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)",
		"ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'",
	}

	for _, stmt := range columns {
		// Check if column exists first
		colName := ""
		switch {
		case stmt == columns[0]:
			colName = "semester"
		case stmt == columns[1]:
			colName = "study_program"
		case stmt == columns[2]:
			colName = "course_level"
		case stmt == columns[3]:
			colName = "instructor_id"
		case stmt == columns[4]:
			colName = "status"
		}

		exists := false
		err := db.QueryRow(`SELECT COUNT(*) > 0 FROM pragma_table_info('course_runs') WHERE name = ?`, colName).Scan(&exists)
		if err == nil && !exists {
			_, err = db.Exec(stmt)
			if err != nil {
				log.Printf("ERROR: could not add column %s: %v", colName, err)
				return
			}
		}
	}

	// Set status for existing runs based on end_date
	_, err = db.Exec(`
		UPDATE course_runs SET status = 'completed'
		WHERE status IN ('active', '') AND end_date < date('now')`)
	if err != nil {
		log.Printf("ERROR: could not update course_runs status: %v", err)
	}

}
