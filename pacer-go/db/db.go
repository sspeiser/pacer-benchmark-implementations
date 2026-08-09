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

	// One-time migration: legacy integer "points" results -> 0-100 percentage.
	if err := migrateTestResultsToPercentage(database); err != nil {
		return nil, fmt.Errorf("migrate test_results: %w", err)
	}

	// One-time migration: course runs gain identity attributes and a status.
	if err := migrateCourseRunIdentity(database); err != nil {
		return nil, fmt.Errorf("migrate course_runs: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// testScoreDivisors maps a test's position within its course (running_number)
// to the historical points scale it was graded out of. Tests 1, 2, 4 and 5
// were out of 60 points; tests 3 and 6 out of 30.
var testScoreDivisors = map[int]float64{
	1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30,
}

// migrateTestResultsToPercentage converts legacy integer "points" test results
// into 0-100 percentage scores, once, on application startup. It is
// idempotent: it only acts while the old "points" column is still present,
// and the new schema ("score") is the state it leaves behind.
//
// The column is recreated as REAL so fractional percentages (e.g. 71.67) can
// be stored exactly; an INTEGER-affinity column would silently round them.
// Rows whose test number is outside the known 1-6 range have no known scale
// and are copied through unconverted, with a warning. Rows whose converted
// value falls outside 0-100 are stored as computed (not clamped) and warned
// about, so the data-quality problem stays visible for manual review.
func migrateTestResultsToPercentage(database *sql.DB) error {
	hasPoints, err := tableHasColumn(database, "test_results", "points")
	if err != nil {
		return err
	}
	if !hasPoints {
		return nil // already migrated (or fresh install)
	}

	log.Println("Migrating test_results: points -> percentage (score)")

	tx, err := database.Begin()
	if err != nil {
		return fmt.Errorf("begin: %w", err)
	}
	defer tx.Rollback()

	if _, err := tx.Exec(`DROP TABLE IF EXISTS test_results_new`); err != nil {
		return fmt.Errorf("cleanup: %w", err)
	}
	if _, err := tx.Exec(`
		CREATE TABLE test_results_new (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
			attended INTEGER NOT NULL DEFAULT 0,
			score REAL,
			passed INTEGER,
			notes TEXT NOT NULL DEFAULT '',
			recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
			recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)`); err != nil {
		return fmt.Errorf("create table: %w", err)
	}

	rows, err := tx.Query(`
		SELECT res.id, res.test_registration_id, res.attended, res.points, res.passed,
		       res.notes, res.recorded_at, res.recorded_by_id, t.running_number
		FROM test_results res
		LEFT JOIN test_registrations tr ON tr.id = res.test_registration_id
		LEFT JOIN tests t ON t.id = tr.test_id`)
	if err != nil {
		return fmt.Errorf("read rows: %w", err)
	}

	type resultRow struct {
		id, regID, attended, recordedBy int64
		points, passed                  sql.NullInt64
		notes, recordedAt               string
		runningNumber                   sql.NullInt64
		score                           *float64
	}

	var converted []resultRow
	for rows.Next() {
		var r resultRow
		if err := rows.Scan(&r.id, &r.regID, &r.attended, &r.points, &r.passed,
			&r.notes, &r.recordedAt, &r.recordedBy, &r.runningNumber); err != nil {
			rows.Close()
			return fmt.Errorf("scan: %w", err)
		}
		if r.points.Valid {
			testNum := int(r.runningNumber.Int64)
			divisor, known := testScoreDivisors[testNum]
			switch {
			case known:
				s := float64(r.points.Int64) * 100.0 / divisor
				r.score = &s
				if s < 0 || s > 100 {
					log.Printf("WARNING: test result id=%d (test %d) converts to %.2f, outside 0-100; value stored as computed for manual review", r.id, testNum, s)
				}
			default:
				// No known scale for this test number: leave the value
				// unconverted rather than guessing, and surface it.
				raw := float64(r.points.Int64)
				r.score = &raw
				log.Printf("WARNING: test result id=%d has test number %d outside the known 1-6 range; score left unconverted for manual review", r.id, testNum)
			}
		}
		converted = append(converted, r)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterate: %w", err)
	}

	for _, r := range converted {
		if _, err := tx.Exec(`
			INSERT INTO test_results_new (id, test_registration_id, attended, score, passed, notes, recorded_at, recorded_by_id)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
			r.id, r.regID, r.attended, r.score, r.passed, r.notes, r.recordedAt, r.recordedBy,
		); err != nil {
			return fmt.Errorf("insert: %w", err)
		}
	}

	if _, err := tx.Exec(`DROP TABLE test_results`); err != nil {
		return fmt.Errorf("drop old table: %w", err)
	}
	if _, err := tx.Exec(`ALTER TABLE test_results_new RENAME TO test_results`); err != nil {
		return fmt.Errorf("rename table: %w", err)
	}
	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit: %w", err)
	}

	log.Printf("Migrated %d test results from points to percentage", len(converted))
	return nil
}

// migrateCourseRunIdentity gives every pre-existing course run its identity
// attributes and a status, once, on application startup. It is idempotent:
// it only acts while the new columns are still missing, and the schema it
// leaves behind is the state a fresh install already has.
//
// The migration assigns every pre-existing run a status of "completed" when
// its scheduled offering period (end date) has already ended, otherwise
// "active" — a rule that is a pure function of the run's existing dates and
// tied to no particular dataset. The four identity attributes — semester,
// study program, course level and instructor — are deliberately left unset:
// the migration fabricates no value and derives none from data that does not
// determine it. Every pre-existing run therefore starts with a Needs review
// indicator until a person completes the attributes through the edit form.
//
// The existing free-text title is kept untouched, and no result,
// registration, enrollment or participant record is altered, re-graded,
// clamped or deleted.
func migrateCourseRunIdentity(database *sql.DB) error {
	hasStatus, err := tableHasColumn(database, "course_runs", "status")
	if err != nil {
		return err
	}
	if hasStatus {
		return nil // already migrated (or fresh install)
	}

	log.Println("Migrating course_runs: adding identity attributes and status")

	statements := []string{
		`ALTER TABLE course_runs ADD COLUMN semester TEXT`,
		`ALTER TABLE course_runs ADD COLUMN study_program TEXT`,
		`ALTER TABLE course_runs ADD COLUMN course_level TEXT`,
		`ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)`,
		`ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'`,
	}
	for _, stmt := range statements {
		if _, err := database.Exec(stmt); err != nil {
			return fmt.Errorf("add column: %w", err)
		}
	}

	// Runs whose offering period has already ended become Completed; the rest
	// stay Active. The status is the only thing derived here.
	today := time.Now().Format("2006-01-02")
	if _, err := database.Exec(`UPDATE course_runs SET status = 'completed' WHERE end_date < ?`, today); err != nil {
		return fmt.Errorf("set status: %w", err)
	}
	return nil
}

// tableHasColumn reports whether a table currently has a column with the given name.
func tableHasColumn(database *sql.DB, table, column string) (bool, error) {
	rows, err := database.Query(fmt.Sprintf("PRAGMA table_info(%s)", table))
	if err != nil {
		return false, err
	}
	defer rows.Close()
	for rows.Next() {
		var cid, notnull, pk int
		var name, ctype string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			return false, err
		}
		if name == column {
			return true, nil
		}
	}
	return false, rows.Err()
}
