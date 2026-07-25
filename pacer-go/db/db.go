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

	if err := migrateTestResultsScore(database); err != nil {
		return nil, fmt.Errorf("migrate test_results score: %w", err)
	}

	if err := migrateCourseRunIdentity(database); err != nil {
		return nil, fmt.Errorf("migrate course run identity: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// testScaleDivisors maps a test's sequence number (1-indexed, per course) to
// the points scale it used to be graded out of, before results were switched
// to storing a percentage directly. Tests 1, 2, 4, 5 were out of 60; 3 and 6
// out of 30.
var testScaleDivisors = map[int]float64{
	1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30,
}

// migrateTestResultsScore converts the legacy test_results.points column
// (raw points, scale depending on the test's running_number) into a
// standalone score column holding a 0-100 percentage. It is safe to run
// against a fresh database (no points column, nothing to do) and safe to run
// more than once: once the points column has been dropped, the migration
// short-circuits immediately.
func migrateTestResultsScore(database *sql.DB) error {
	hasPoints, err := columnExists(database, "test_results", "points")
	if err != nil {
		return err
	}
	if !hasPoints {
		return nil
	}

	hasScore, err := columnExists(database, "test_results", "score")
	if err != nil {
		return err
	}
	if !hasScore {
		if _, err := database.Exec(`ALTER TABLE test_results ADD COLUMN score REAL`); err != nil {
			return err
		}
	}

	rows, err := database.Query(`
		SELECT r.id, r.points, t.running_number
		FROM test_results r
		JOIN test_registrations reg ON reg.id = r.test_registration_id
		JOIN tests t ON t.id = reg.test_id`)
	if err != nil {
		return err
	}
	type resultRow struct {
		id            int64
		points        sql.NullInt64
		runningNumber int
	}
	var toMigrate []resultRow
	for rows.Next() {
		var rr resultRow
		if err := rows.Scan(&rr.id, &rr.points, &rr.runningNumber); err != nil {
			rows.Close()
			return err
		}
		toMigrate = append(toMigrate, rr)
	}
	if err := rows.Err(); err != nil {
		return err
	}
	rows.Close()

	for _, rr := range toMigrate {
		if !rr.points.Valid {
			continue // no recorded score before, none after
		}
		divisor, known := testScaleDivisors[rr.runningNumber]
		var score float64
		if known {
			score = float64(rr.points.Int64) / divisor * 100
			if score < 0 || score > 100 {
				log.Printf("WARNING: migrated test_results.id=%d has out-of-range score %.4f (points=%d, test running_number=%d, divisor=%.0f) — review by hand",
					rr.id, score, rr.points.Int64, rr.runningNumber, divisor)
			}
		} else {
			// Unknown scale: leave the raw points value unconverted rather
			// than guessing at a divisor.
			score = float64(rr.points.Int64)
			log.Printf("WARNING: migrated test_results.id=%d has test running_number=%d outside the known 1-6 scale — left unconverted at raw points value %d, review by hand",
				rr.id, rr.runningNumber, rr.points.Int64)
		}
		if _, err := database.Exec(`UPDATE test_results SET score = ? WHERE id = ?`, score, rr.id); err != nil {
			return err
		}
	}

	if _, err := database.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return err
	}
	return nil
}

// migrateCourseRunIdentity adds the identity attributes (semester, study
// program, course level, instructor) and status introduced to course runs.
// It is safe against a fresh database (schema.sql already defines the
// columns, so there is nothing to add) and safe to run more than once: each
// column is only added, and status only backfilled, the first time it's
// found missing.
//
// The four identity attributes are always left unset (empty string / NULL) —
// the migration fabricates no value for them. Status is set as a pure
// function of the run's existing start/end dates: Completed if the run's
// scheduled offering period has already ended, Active otherwise. This only
// happens once, when the status column is first added, so a status set by a
// person afterward through the edit form is never overwritten by a later
// restart.
func migrateCourseRunIdentity(database *sql.DB) error {
	columns := []struct {
		name string
		ddl  string
	}{
		{"semester", `ALTER TABLE course_runs ADD COLUMN semester TEXT NOT NULL DEFAULT ''`},
		{"study_program", `ALTER TABLE course_runs ADD COLUMN study_program TEXT NOT NULL DEFAULT ''`},
		{"course_level", `ALTER TABLE course_runs ADD COLUMN course_level TEXT NOT NULL DEFAULT ''`},
		{"instructor_id", `ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)`},
		{"status", `ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'`},
	}

	statusJustAdded := false
	for _, c := range columns {
		exists, err := columnExists(database, "course_runs", c.name)
		if err != nil {
			return err
		}
		if exists {
			continue
		}
		if _, err := database.Exec(c.ddl); err != nil {
			return err
		}
		if c.name == "status" {
			statusJustAdded = true
		}
	}

	if statusJustAdded {
		berlin, err := time.LoadLocation("Europe/Berlin")
		if err != nil {
			berlin = time.UTC
		}
		today := time.Now().In(berlin).Format("2006-01-02")
		if _, err := database.Exec(
			`UPDATE course_runs SET status = 'completed' WHERE end_date < ?`, today,
		); err != nil {
			return err
		}
	}

	return nil
}

// columnExists reports whether the given column is present on the given table.
func columnExists(database *sql.DB, table, column string) (bool, error) {
	rows, err := database.Query(fmt.Sprintf(`PRAGMA table_info(%s)`, table))
	if err != nil {
		return false, err
	}
	defer rows.Close()

	for rows.Next() {
		var cid int
		var name, ctype string
		var notNull, pk int
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notNull, &dflt, &pk); err != nil {
			return false, err
		}
		if name == column {
			return true, nil
		}
	}
	return false, rows.Err()
}
