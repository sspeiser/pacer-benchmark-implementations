package db

import (
	"database/sql"
	_ "embed"
	"fmt"
	"log"
	"time"

	_ "modernc.org/sqlite"
)

//go:embed schema.sql
var schemaSQL string

var DB *sql.DB

// getTestDivisor returns the original points scale divisor for a test's running_number.
// Tests 1, 2, 4, 5 were out of 60; tests 3 and 6 were out of 30.
func getTestDivisor(runningNumber int) (int, bool) {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60, true
	case 3, 6:
		return 30, true
	default:
		return 0, false
	}
}

// migrateCourseRunIdentity adds identity columns to course_runs and sets status
// for pre-existing runs. This is idempotent.
func migrateCourseRunIdentity(database *sql.DB) error {
	// Check if already migrated by looking for the semester column on course_runs
	rows, err := database.Query(`PRAGMA table_info(course_runs)`)
	if err != nil {
		return fmt.Errorf("query PRAGMA: %w", err)
	}
	defer rows.Close()

	type colInfo struct {
		cid      int
		name     string
		colType  string
		notnull  int
		dflt     sql.NullString
		pk       int
	}
	var columns []colInfo
	for rows.Next() {
		var c colInfo
		if err := rows.Scan(&c.cid, &c.name, &c.colType, &c.notnull, &c.dflt, &c.pk); err != nil {
			continue
		}
		columns = append(columns, c)
	}

	hasSemester := false
	hasStudyProgram := false
	hasCourseLevel := false
	hasAssignedInstructor := false
	hasStatus := false

	for _, c := range columns {
		switch c.name {
		case "semester":
			hasSemester = true
		case "study_program":
			hasStudyProgram = true
		case "course_level":
			hasCourseLevel = true
		case "assigned_instructor_id":
			hasAssignedInstructor = true
		case "status":
			hasStatus = true
		}
	}

	if hasSemester && hasStudyProgram && hasCourseLevel && hasAssignedInstructor && hasStatus {
		log.Println("Migration: course_runs identity columns already present (idempotent)")
		return nil
	}

	// Add missing columns using IF NOT EXISTS patterns that work with SQLite
	alterColumns := []struct {
		col    string
		exists *bool
		sql    string
	}{
		{"semester", &hasSemester, `ALTER TABLE course_runs ADD COLUMN semester TEXT`},
		{"study_program", &hasStudyProgram, `ALTER TABLE course_runs ADD COLUMN study_program TEXT`},
		{"course_level", &hasCourseLevel, `ALTER TABLE course_runs ADD COLUMN course_level TEXT`},
		{"assigned_instructor_id", &hasAssignedInstructor, `ALTER TABLE course_runs ADD COLUMN assigned_instructor_id INTEGER REFERENCES users(id) ON DELETE SET NULL`},
	}

	for _, ac := range alterColumns {
		if !*ac.exists {
			log.Printf("Adding column %s to course_runs", ac.col)
			_, err := database.Exec(ac.sql)
			if err != nil {
				return fmt.Errorf("add column %s: %w", ac.col, err)
			}
		}
	}

	// Add status column - it has a NOT NULL default so we need special handling
	if !hasStatus {
		log.Println("Adding status column to course_runs")
		// First add without NOT NULL, then set defaults, then can't easily make NOT NULL in SQLite
		// But since schema.sql already defines it with NOT NULL DEFAULT 'active', new DBs get that.
		// For migrations we just add Nullable and set defaults.
		_, err := database.Exec(`ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'`)
		if err != nil {
			return fmt.Errorf("add status column: %w", err)
		}
	}

	// Set status for pre-existing runs that still have the default 'active':
	// If end_date is in the past, set to 'completed', otherwise keep 'active'.
	type runInfo struct {
		ID      int64
		EndDate string
	}

	var pendingRunStatuses []runInfo
	statusRows, err := database.Query(`SELECT id, end_date FROM course_runs WHERE status = 'active'`)
	if err != nil {
		return fmt.Errorf("query runs for status migration: %w", err)
	}
	defer statusRows.Close()
	for statusRows.Next() {
		var r runInfo
		if err := statusRows.Scan(&r.ID, &r.EndDate); err != nil {
			continue
		}
		pendingRunStatuses = append(pendingRunStatuses, r)
	}

	for _, r := range pendingRunStatuses {
		endDate, err := time.Parse("2006-01-02", r.EndDate)
		if err != nil {
			// If we can't parse the date, leave as active
			continue
		}
		// Check if end date (end of day) has passed
		berlin, _ := time.LoadLocation("Europe/Berlin")
		endOfDay := time.Date(endDate.Year(), endDate.Month(), endDate.Day(), 23, 59, 59, 0, berlin)
		if endOfDay.Before(time.Now()) {
			_, err := database.Exec(`UPDATE course_runs SET status = 'completed' WHERE id = ?`, r.ID)
			if err != nil {
				return fmt.Errorf("update run %d status: %w", r.ID, err)
			}
			log.Printf("Run %d: end_date past → status set to completed", r.ID)
		}
	}

	log.Println("Migration complete: course_runs identity columns added")
	return nil
}

// migrateTestResultsPercentage converts the old points-based test results to percentages.
// This runs on startup and is idempotent.
func migrateTestResultsPercentage(database *sql.DB) error {
	// Check if already migrated: iterate PRAGMA table_info looking for "percentage" column.
	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return fmt.Errorf("query PRAGMA: %w", err)
	}
	defer rows.Close()

	foundPercentage := false
	for rows.Next() {
		var cid, notnull, pk int
		var name, colType string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &colType, &notnull, &dflt, &pk); err != nil {
			continue
		}
		if name == "percentage" {
			foundPercentage = true
			break
		}
	}

	if foundPercentage {
		log.Println("Migration: test_results already uses percentage column (idempotent)")
		return nil // already migrated
	}

	log.Println("Migrating test_results: converting points → percentage")

	// Get all existing test results with their points and the associated test running_number.
	resultsRows, err := database.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations treg ON treg.id = tr.test_registration_id
		JOIN tests t ON t.id = treg.test_id
	`)
	if err != nil {
		return fmt.Errorf("query test_results for migration: %w", err)
	}
	defer resultsRows.Close()

	type pendingUpdate struct {
		ResultID    int64
		Percentage  float64
		TestNum     int
		HasDivisor  bool
		PointsValid bool
	}
	var updates []pendingUpdate

	for resultsRows.Next() {
		var id, runningNumber int
		var points sql.NullInt64
		if err := resultsRows.Scan(&id, &points, &runningNumber); err != nil {
			continue
		}
		divisor, ok := getTestDivisor(runningNumber)
		entry := pendingUpdate{
			ResultID:    int64(id),
			TestNum:     runningNumber,
			HasDivisor:  ok,
			PointsValid: points.Valid,
		}
		if points.Valid {
			if ok {
				pct := float64(points.Int64) / float64(divisor) * 100.0
				entry.Percentage = pct
				if pct < 0 || pct > 100 {
					log.Printf("WARNING: test result id=%d on test #%d converts to %.2f%% (out of 0-100 range, not clamped)",
						id, runningNumber, pct)
				}
			} else {
				// No known divisor — leave unconverted (NULL)
				log.Printf("WARNING: test result id=%d on test #%d has no known scale leaving unconverted",
					id, runningNumber)
			}
		}
		updates = append(updates, entry)
	}

	// Add the new percentage column if it doesn't exist.
	database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`)

	// Apply updates.
	for _, u := range updates {
		var pctFloat sql.NullFloat64
		if u.PointsValid && u.HasDivisor {
			pctFloat = sql.NullFloat64{Float64: u.Percentage, Valid: true}
		}
		_, err := database.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, pctFloat, u.ResultID)
		if err != nil {
			return fmt.Errorf("update result %d: %w", u.ResultID, err)
		}
	}

	// Drop old points column.
	_, err = database.Exec(`ALTER TABLE test_results DROP COLUMN points`)
	if err != nil {
		return fmt.Errorf("drop points column: %w", err)
	}

	log.Println("Migration complete: test_results converted to percentage")
	return nil
}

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

	// Run migration to convert old points → percentage
	if err := migrateTestResultsPercentage(database); err != nil {
		return nil, fmt.Errorf("run migration: %w", err)
	}

	// Run migration for course run identity columns
	if err := migrateCourseRunIdentity(database); err != nil {
		return nil, fmt.Errorf("run identity migration: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}
