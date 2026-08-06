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
	if err := migrateTestResults(database); err != nil {
		return nil, fmt.Errorf("migrate test results: %w", err)
	}
	if err := migrateCourseRuns(database); err != nil {
		return nil, fmt.Errorf("migrate course runs: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

func migrateCourseRuns(database *sql.DB) error {
	rows, err := database.Query(`PRAGMA table_info(course_runs)`)
	if err != nil {
		return err
	}
	seen := map[string]bool{}
	for rows.Next() {
		var cid, nn, pk int
		var name, typ string
		var d any
		if err := rows.Scan(&cid, &name, &typ, &nn, &d, &pk); err != nil {
			rows.Close()
			return err
		}
		seen[name] = true
	}
	rows.Close()
	add := []string{
		`ALTER TABLE course_runs ADD COLUMN semester TEXT`,
		`ALTER TABLE course_runs ADD COLUMN study_program TEXT`,
		`ALTER TABLE course_runs ADD COLUMN course_level TEXT`,
		`ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id) ON DELETE SET NULL`,
		`ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'Active'`,
	}
	legacyStatus := !seen["status"]
	names := []string{"semester", "study_program", "course_level", "instructor_id", "status"}
	for i, name := range names {
		if !seen[name] {
			if _, err := database.Exec(add[i]); err != nil {
				return err
			}
		}
	}
	// Only fill status for legacy rows; identity fields intentionally remain NULL.
	if legacyStatus {
		_, err = database.Exec(`UPDATE course_runs SET status = CASE WHEN end_date < date('now') THEN 'Completed' ELSE 'Active' END`)
	} else {
		_, err = database.Exec(`UPDATE course_runs SET status = CASE WHEN end_date < date('now') THEN 'Completed' ELSE 'Active' END WHERE status IS NULL OR status = ''`)
	}
	return err
}

// migrateTestResults converts the original integer points column exactly once.
func migrateTestResults(database *sql.DB) error {
	var applied int
	if err := database.QueryRow(`SELECT COUNT(*) FROM schema_migrations WHERE version = 'percentage-results-v1'`).Scan(&applied); err != nil {
		return err
	}
	if applied != 0 {
		return nil
	}

	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return err
	}
	oldColumn, newColumn := false, false
	for rows.Next() {
		var cid, notnull, pk int
		var name, typ string
		var dflt any
		if err := rows.Scan(&cid, &name, &typ, &notnull, &dflt, &pk); err != nil {
			rows.Close()
			return err
		}
		oldColumn = oldColumn || name == "points"
		newColumn = newColumn || name == "percentage"
	}
	rows.Close()
	if oldColumn && !newColumn {
		if _, err := database.Exec(`ALTER TABLE test_results RENAME COLUMN points TO percentage`); err != nil {
			return err
		}
	}

	tx, err := database.Begin()
	if err != nil {
		return err
	}
	rows, err = tx.Query(`SELECT res.id, t.running_number, res.percentage FROM test_results res JOIN test_registrations tr ON tr.id = res.test_registration_id JOIN tests t ON t.id = tr.test_id WHERE res.percentage IS NOT NULL`)
	if err != nil {
		tx.Rollback()
		return err
	}
	for rows.Next() {
		var id int64
		var number int
		var value float64
		if err := rows.Scan(&id, &number, &value); err != nil {
			rows.Close()
			tx.Rollback()
			return err
		}
		divisor := 0.0
		switch number {
		case 1, 2, 4, 5:
			divisor = 60
		case 3, 6:
			divisor = 30
		}
		if divisor == 0 {
			log.Printf("WARNING: test result %d has unknown test number %d; value left unconverted", id, number)
			continue
		}
		converted := value / divisor * 100
		if converted < 0 || converted > 100 {
			log.Printf("WARNING: test result %d converts to out-of-range percentage %g", id, converted)
		}
		if _, err := tx.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, converted, id); err != nil {
			rows.Close()
			tx.Rollback()
			return err
		}
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		tx.Rollback()
		return err
	}
	rows.Close()
	if _, err := tx.Exec(`INSERT INTO schema_migrations(version) VALUES ('percentage-results-v1')`); err != nil {
		tx.Rollback()
		return err
	}
	return tx.Commit()
}
