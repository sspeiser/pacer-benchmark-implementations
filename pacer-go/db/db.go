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

	// Apply schema, then migrate databases created by older versions.
	if _, err := database.Exec(schemaSQL); err != nil {
		return nil, fmt.Errorf("apply schema: %w", err)
	}
	if err := migrateTestResultPercentages(database); err != nil {
		database.Close()
		return nil, fmt.Errorf("migrate test result percentages: %w", err)
	}
	if err := migrateCourseRunIdentity(database); err != nil {
		database.Close()
		return nil, fmt.Errorf("migrate course run identity: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migrateCourseRunIdentity adds nullable identity fields to old databases. The
// presence of each column is the migration marker. Existing runs receive only
// the status that can be derived from their offering period.
func migrateCourseRunIdentity(database *sql.DB) error {
	rows, err := database.Query(`PRAGMA table_info(course_runs)`)
	if err != nil {
		return err
	}
	columns := make(map[string]bool)
	for rows.Next() {
		var cid, notNull, pk int
		var name, columnType string
		var defaultValue any
		if err := rows.Scan(&cid, &name, &columnType, &notNull, &defaultValue, &pk); err != nil {
			rows.Close()
			return err
		}
		columns[name] = true
	}
	if err := rows.Close(); err != nil {
		return err
	}

	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	additions := []struct{ name, definition string }{
		{"semester", "TEXT"},
		{"study_program", "TEXT"},
		{"course_level", "TEXT"},
		{"instructor_id", "INTEGER REFERENCES users(id) ON DELETE SET NULL"},
		{"status", "TEXT"},
	}
	statusAdded := false
	for _, addition := range additions {
		if columns[addition.name] {
			continue
		}
		if _, err := tx.Exec(`ALTER TABLE course_runs ADD COLUMN ` + addition.name + ` ` + addition.definition); err != nil {
			return err
		}
		if addition.name == "status" {
			statusAdded = true
		}
	}
	if statusAdded {
		if _, err := tx.Exec(`UPDATE course_runs SET status = CASE WHEN date(end_date) < date('now') THEN 'completed' ELSE 'active' END WHERE status IS NULL`); err != nil {
			return err
		}
	}
	return tx.Commit()
}

// migrateTestResultPercentages performs the one-time points-to-percentage
// conversion. The column rename is the migration marker, making this safe to
// run at every startup without converting a percentage twice.
func migrateTestResultPercentages(database *sql.DB) error {
	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return err
	}
	hasPoints := false
	for rows.Next() {
		var cid, notNull, pk int
		var name, columnType string
		var defaultValue any
		if err := rows.Scan(&cid, &name, &columnType, &notNull, &defaultValue, &pk); err != nil {
			rows.Close()
			return err
		}
		if name == "points" {
			hasPoints = true
		}
	}
	if err := rows.Close(); err != nil {
		return err
	}
	if !hasPoints {
		return nil
	}

	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	// Unknown test numbers deliberately remain unchanged and are called out for
	// manual review rather than being converted using a guessed scale.
	unknown, err := tx.Query(`
		SELECT res.id, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL AND t.running_number NOT BETWEEN 1 AND 6`)
	if err != nil {
		return err
	}
	for unknown.Next() {
		var resultID int64
		var testNumber int
		if err := unknown.Scan(&resultID, &testNumber); err != nil {
			unknown.Close()
			return err
		}
		log.Printf("WARNING: test result %d has unknown scale for test number %d; leaving value unconverted", resultID, testNumber)
	}
	if err := unknown.Close(); err != nil {
		return err
	}

	if _, err := tx.Exec(`ALTER TABLE test_results RENAME COLUMN points TO percentage`); err != nil {
		return err
	}
	if _, err := tx.Exec(`
		UPDATE test_results
		SET percentage = percentage * 100.0 / CASE
			WHEN (SELECT t.running_number FROM test_registrations tr JOIN tests t ON t.id = tr.test_id WHERE tr.id = test_results.test_registration_id) IN (3, 6) THEN 30.0
			ELSE 60.0
		END
		WHERE percentage IS NOT NULL
		  AND (SELECT t.running_number FROM test_registrations tr JOIN tests t ON t.id = tr.test_id WHERE tr.id = test_results.test_registration_id) BETWEEN 1 AND 6`); err != nil {
		return err
	}

	invalid, err := tx.Query(`
		SELECT res.id, res.percentage
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE t.running_number BETWEEN 1 AND 6
		  AND res.percentage IS NOT NULL
		  AND (res.percentage < 0 OR res.percentage > 100)`)
	if err != nil {
		return err
	}
	for invalid.Next() {
		var resultID int64
		var percentage float64
		if err := invalid.Scan(&resultID, &percentage); err != nil {
			invalid.Close()
			return err
		}
		log.Printf("WARNING: test result %d converted to out-of-range percentage %g; value was not clamped", resultID, percentage)
	}
	if err := invalid.Close(); err != nil {
		return err
	}

	return tx.Commit()
}
