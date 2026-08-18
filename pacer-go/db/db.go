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

	// Apply one-time data migrations (idempotent)
	if err := migratePointsToPercentage(database); err != nil {
		return nil, fmt.Errorf("migrate: %w", err)
	}
	if err := migrateCourseRunIdentity(database); err != nil {
		return nil, fmt.Errorf("migrate: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// testScales maps a test's sequence number within its course (1-indexed
// running_number) to the points scale it was historically graded on.
// Tests 1, 2, 4 and 5 were graded out of 60; tests 3 and 6 out of 30.
var testScales = map[int]int{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// migratePointsToPercentage converts the legacy unscaled points column in
// test_results to a 0-100 percentage. Each stored points value is divided by
// the scale for its test's sequence number and multiplied by 100. Rows with a
// test number that has no known scale are left unconverted and flagged for
// manual review, and values that convert outside 0-100 are stored as-is
// (never clamped) and flagged. Null scores stay null.
//
// The migration is idempotent: once the column has been renamed to
// percentage, later runs are a no-op.
func migratePointsToPercentage(database *sql.DB) error {
	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return fmt.Errorf("inspect test_results: %w", err)
	}
	hasPoints, hasPercentage := false, false
	for rows.Next() {
		var cid, notnull, pk int
		var name, ctype string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			rows.Close()
			return fmt.Errorf("inspect test_results: %w", err)
		}
		switch name {
		case "points":
			hasPoints = true
		case "percentage":
			hasPercentage = true
		}
	}
	rowsErr := rows.Err()
	rows.Close()
	if rowsErr != nil {
		return fmt.Errorf("inspect test_results: %w", rowsErr)
	}

	if hasPercentage {
		// Already migrated.
		return nil
	}
	if !hasPoints {
		return fmt.Errorf("test_results has neither a points nor a percentage column")
	}

	// Convert each recorded score using the scale of its test.
	resultRows, err := database.Query(`
		SELECT res.id, res.points, u.first_name, u.last_name, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		JOIN users u ON u.id = tr.user_id
		WHERE res.points IS NOT NULL
		ORDER BY res.id`)
	if err != nil {
		return fmt.Errorf("load test results: %w", err)
	}
	defer resultRows.Close()

	for resultRows.Next() {
		var resID int64
		var points float64
		var testNumber int
		var firstName, lastName string
		if err := resultRows.Scan(&resID, &points, &firstName, &lastName, &testNumber); err != nil {
			return fmt.Errorf("load test results: %w", err)
		}

		scale, ok := testScales[testNumber]
		if !ok {
			log.Printf("WARNING: test result %d (%s %s, test %d) holds %v points but test number %d has no known scale; left unconverted — review manually",
				resID, firstName, lastName, testNumber, points, testNumber)
			continue
		}

		percentage := points / float64(scale) * 100
		if percentage < 0 || percentage > 100 {
			log.Printf("WARNING: test result %d (%s %s, test %d) converts to %v%%, outside 0-100; stored as-is — review manually",
				resID, firstName, lastName, testNumber, percentage)
		}
		if _, err := database.Exec(`UPDATE test_results SET points = ? WHERE id = ?`, percentage, resID); err != nil {
			return fmt.Errorf("convert test result %d: %w", resID, err)
		}
	}
	if err := resultRows.Err(); err != nil {
		return fmt.Errorf("load test results: %w", err)
	}

	// Retype the column as REAL and rename it to reflect the new semantics.
	if _, err := database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
		return fmt.Errorf("add percentage column: %w", err)
	}
	if _, err := database.Exec(`UPDATE test_results SET percentage = points`); err != nil {
		return fmt.Errorf("copy points into percentage: %w", err)
	}
	if _, err := database.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return fmt.Errorf("drop points column: %w", err)
	}
	log.Printf("Migrated test_results: points converted to percentage")
	return nil
}

// migrateCourseRunIdentity brings pre-existing course runs into the
// identity-bearing shape: it adds the semester, study program, course level,
// assigned instructor and status columns when they are missing, and assigns
// a status to runs from before the change.
//
// The status rule is a pure function of the run's existing dates: runs whose
// scheduled offering period has already ended are Completed, the rest are
// Active. The four identity attributes are deliberately left unset — no value
// is fabricated or derived from data that does not determine it.
//
// The migration is idempotent: once the status column exists, later runs are
// a no-op and any status entered through the UI is left untouched.
func migrateCourseRunIdentity(database *sql.DB) error {
	rows, err := database.Query(`PRAGMA table_info(course_runs)`)
	if err != nil {
		return fmt.Errorf("inspect course_runs: %w", err)
	}
	existing := make(map[string]bool)
	for rows.Next() {
		var cid, notnull, pk int
		var name, ctype string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			rows.Close()
			return fmt.Errorf("inspect course_runs: %w", err)
		}
		existing[name] = true
	}
	rowsErr := rows.Err()
	rows.Close()
	if rowsErr != nil {
		return fmt.Errorf("inspect course_runs: %w", rowsErr)
	}
	statusExisted := existing["status"]

	added := 0
	for name, def := range map[string]string{
		"semester":      "TEXT NOT NULL DEFAULT ''",
		"study_program": "TEXT NOT NULL DEFAULT ''",
		"course_level":  "TEXT NOT NULL DEFAULT ''",
		"instructor_id": "INTEGER REFERENCES users(id) ON DELETE SET NULL",
		"status":        "TEXT NOT NULL DEFAULT 'ACTIVE'",
	} {
		if existing[name] {
			continue
		}
		if _, err := database.Exec(fmt.Sprintf("ALTER TABLE course_runs ADD COLUMN %s %s", name, def)); err != nil {
			return fmt.Errorf("add course_runs.%s: %w", name, err)
		}
		added++
	}

	if !statusExisted {
		berlin, _ := time.LoadLocation("Europe/Berlin")
		today := time.Now().In(berlin).Format("2006-01-02")
		if _, err := database.Exec(`
			UPDATE course_runs
			SET status = CASE WHEN end_date < ? THEN 'COMPLETED' ELSE 'ACTIVE' END`, today); err != nil {
			return fmt.Errorf("assign initial run status: %w", err)
		}
	}

	if added > 0 || !statusExisted {
		log.Printf("Migrated course_runs: identity columns in place (added %d)", added)
	}
	return nil
}
