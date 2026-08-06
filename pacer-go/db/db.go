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

	// Run migrations
	if err := migrate(database); err != nil {
		return nil, fmt.Errorf("migrate test_results: %w", err)
	}

	// Run course run identity migration
	if err := migrateCourseRunsIdentity(database); err != nil {
		return nil, fmt.Errorf("migrate course_runs: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// getPercent returns the percentage divisor for a given test running number.
// Tests 1,2,4,5 were out of 60; tests 3,6 were out of 30.
func getPercent(runningNumber int) (float64, bool) {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60.0, true
	case 3, 6:
		return 30.0, true
	default:
		return 0, false
	}
}

// migrate converts the old points-based test_results to percentage-based.
// It is idempotent — safe to run against an already-migrated database.
func migrate(database *sql.DB) error {
	// Check if migration is needed by checking if 'points' column exists and 'percentage' does not.
	var hasPoints, hasPercentage int
	database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name='points'`).Scan(&hasPoints)
	database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name='percentage'`).Scan(&hasPercentage)

	if hasPoints == 0 || hasPercentage > 0 {
		// Already migrated or already in target shape.
		return nil
	}

	log.Println("Migrating test_results: points → percentage")

	tx, err := database.Begin()
	if err != nil {
		return fmt.Errorf("begin migration tx: %w", err)
	}
	defer tx.Rollback()

	// Build new table with percentage column
	_, err = tx.Exec(`
		CREATE TABLE test_results_new (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
			attended INTEGER NOT NULL DEFAULT 0,
			percentage REAL,
			passed INTEGER,
			notes TEXT NOT NULL DEFAULT '',
			recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
			recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)`)
	if err != nil {
		return fmt.Errorf("create test_results_new: %w", err)
	}

	// Load all test results with their test running_number for the conversion.
	rows, err := tx.Query(`
		SELECT tr.id, tr.test_registration_id, tr.attended, tr.points, tr.passed,
		       tr.notes, tr.recorded_at, tr.recorded_by_id, t.running_number
		FROM test_results tr
		JOIN test_registrations reg ON reg.id = tr.test_registration_id
		JOIN tests t ON t.id = reg.test_id`)
	if err != nil {
		return fmt.Errorf("query old results: %w", err)
	}
	defer rows.Close()

	insertStmt, err := tx.Prepare(`
		INSERT INTO test_results_new (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?)`)
	if err != nil {
		return fmt.Errorf("prepare insert: %w", err)
	}
	defer insertStmt.Close()

	for rows.Next() {
		var (
			id              int64
			regID           int64
			attended        int
			points          sql.NullFloat64
			passed          sql.NullInt64
			notes           string
			recordedAt      string
			recordedByID    sql.NullInt64
			runningNumber   int
		)
		if err := rows.Scan(&id, &regID, &attended, &points, &passed, &notes, &recordedAt, &recordedByID, &runningNumber); err != nil {
			return fmt.Errorf("scan result: %w", err)
		}

		var percentage *float64
		if points.Valid {
			divisor, ok := getPercent(runningNumber)
			if !ok {
				log.Printf("WARNING: test result id=%d references test running_number=%d which has no known scale — value left unconverted (raw points=%v)",
					id, runningNumber, points.Float64)
				// Store the raw value as-is (it's clearly wrong for percentage semantics)
				pct := points.Float64
				percentage = &pct
			} else {
				pct := points.Float64 / divisor * 100.0
				if pct < 0 || pct > 100 {
					log.Printf("WARNING: test result id=%d (test #%d) converted to %v%% which is outside 0-100 — stored without clamping",
						id, runningNumber, pct)
				}
				percentage = &pct
			}
		}

		if _, err := insertStmt.Exec(id, regID, attended, percentage, passed, notes, recordedAt, &recordedByID); err != nil {
			return fmt.Errorf("insert result %d: %w", err)
		}
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("rows iteration: %w", err)
	}

	// Drop old table and rename new one
	if _, err := tx.Exec(`DROP TABLE test_results`); err != nil {
		return fmt.Errorf("drop old table: %w", err)
	}
	if _, err := tx.Exec(`ALTER TABLE test_results_new RENAME TO test_results`); err != nil {
		return fmt.Errorf("rename new table: %w", err)
	}

	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration: %w", err)
	}

	log.Println("Migration complete: points → percentage")
	return nil
}

// migrateCourseRunsIdentity adds the identity-bearing columns to course_runs.
// It is idempotent — safe to run against an already-migrated database.
func migrateCourseRunsIdentity(database *sql.DB) error {
	// Check if we need to add semester column
	var hasSemester, hasStudyProgram, hasCourseLevel, hasInstructorID, hasStatus int
	database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name='semester'`).Scan(&hasSemester)
	database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name='study_program'`).Scan(&hasStudyProgram)
	database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name='course_level'`).Scan(&hasCourseLevel)
	database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name='instructor_id'`).Scan(&hasInstructorID)
	database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name='status'`).Scan(&hasStatus)

	if hasSemester > 0 && hasStudyProgram > 0 && hasCourseLevel > 0 && hasInstructorID > 0 && hasStatus > 0 {
		// Already migrated or already in target shape.
		return nil
	}

	log.Println("Migrating course_runs: adding identity columns")

	tx, err := database.Begin()
	if err != nil {
		return fmt.Errorf("begin migration tx: %w", err)
	}
	defer tx.Rollback()

	// Add new columns if they don't exist (SQLite allows this, idempotent via IF NOT EXISTS check above)
	if hasSemester == 0 {
		if _, err := tx.Exec(`ALTER TABLE course_runs ADD COLUMN semester TEXT`); err != nil {
			return fmt.Errorf("add semester column: %w", err)
		}
	}
	if hasStudyProgram == 0 {
		if _, err := tx.Exec(`ALTER TABLE course_runs ADD COLUMN study_program TEXT`); err != nil {
			return fmt.Errorf("add study_program column: %w", err)
		}
	}
	if hasCourseLevel == 0 {
		if _, err := tx.Exec(`ALTER TABLE course_runs ADD COLUMN course_level TEXT`); err != nil {
			return fmt.Errorf("add course_level column: %w", err)
		}
	}
	if hasInstructorID == 0 {
		if _, err := tx.Exec(`ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)`); err != nil {
			return fmt.Errorf("add instructor_id column: %w", err)
		}
	}
	if hasStatus == 0 {
		if _, err := tx.Exec(`ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'`); err != nil {
			return fmt.Errorf("add status column: %w", err)
		}
	}

	// Set status based on end_date: Completed if the run has ended, otherwise Active.
	now := time.Now().Format("2006-01-02")
	_, err = tx.Exec(`UPDATE course_runs SET status = CASE WHEN end_date < ? THEN 'completed' ELSE 'active' END`, now)
	if err != nil {
		return fmt.Errorf("set initial status: %w", err)
	}

	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration: %w", err)
	}

	log.Println("Migration complete: course_runs identity columns")
	return nil
}
