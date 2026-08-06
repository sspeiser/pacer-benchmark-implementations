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

	if err := migrateScorePercentage(database); err != nil {
		return nil, fmt.Errorf("migrate score percentage: %w", err)
	}

	if err := migrateCourseRunsIdentity(database); err != nil {
		return nil, fmt.Errorf("migrate course runs identity: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

func migrateScorePercentage(db *sql.DB) error {
	var count int
	err := db.QueryRow(`SELECT count(*) FROM pragma_table_info('test_results') WHERE name='points'`).Scan(&count)
	if err != nil {
		return err
	}

	if count == 0 {
		// migration already run or points column doesn't exist
		return nil
	}

	log.Println("Migrating test results: points -> score_percentage...")

	// Rename the column. SQLite supports this since 3.25.0.
	_, err = db.Exec(`ALTER TABLE test_results RENAME COLUMN points TO score_percentage`)
	if err != nil {
		return fmt.Errorf("rename column: %w", err)
	}

	// Now convert existing data.
	rows, err := db.Query(`
		SELECT tr.id, t.running_number, tr.score_percentage 
		FROM test_results tr
		JOIN test_registrations reg ON tr.test_registration_id = reg.id
		JOIN tests t ON reg.test_id = t.id
		WHERE tr.score_percentage IS NOT NULL
	`)
	if err != nil {
		return fmt.Errorf("query results for migration: %w", err)
	}
	defer rows.Close()

	for rows.Next() {
		var id int64
		var runningNumber int
		var points float64
		if err := rows.Scan(&id, &runningNumber, &points); err != nil {
			return fmt.Errorf("scan result: %w", err)
		}

		var divisor float64
		switch runningNumber {
		case 1, 2, 4, 5:
			divisor = 60
		case 3, 6:
			divisor = 30
		default:
			log.Printf("WARNING: No scale for test #%d (result ID %d), leaving unconverted", runningNumber, id)
			continue
		}

		percentage := (points / divisor) * 100
		if percentage < 0 || percentage > 100 {
			log.Printf("WARNING: Result ID %d converted to out-of-range value: %.2f%%", id, percentage)
		}

		_, err = db.Exec(`UPDATE test_results SET score_percentage = ? WHERE id = ?`, percentage, id)
		if err != nil {
			return fmt.Errorf("update result %d: %w", err)
		}
	}

	return nil
}

func migrateCourseRunsIdentity(db *sql.DB) error {
	// 1. Add new columns if they don't exist
	columnsToAdd := []struct {
		name string
		def  string
	}{
		{"semester", "TEXT"},
		{"study_program", "TEXT"},
		{"course_level", "TEXT"},
		{"instructor_id", "INTEGER REFERENCES users(id)"},
		{"status", "TEXT NOT NULL DEFAULT 'active'"},
	}

	for _, col := range columnsToAdd {
		var count int
		err := db.QueryRow(`SELECT count(*) FROM pragma_table_info('course_runs') WHERE name=?`, col.name).Scan(&count)
		if err != nil {
			return fmt.Errorf("check column %s: %v", col.name, err)
		}

		if count == 0 {
			log.Printf("Adding column %s to course_runs...", col.name)
			_, err = db.Exec(fmt.Sprintf(`ALTER TABLE course_runs ADD COLUMN %s %s`, col.name, col.def))
			if err != nil {
				return fmt.Errorf("add column %s: %w", col.name, err)
			}
		}
	}

	// 2. Update status of pre-existing runs based on end_date
	log.Println("Updating course run statuses...")
	now := time.Now().Format("2006-01-02")
	
	rows, err := db.Query(`SELECT id, end_date FROM course_runs`)
	if err != nil {
		return fmt.Errorf("query runs for status migration: %w", err)
	}
	defer rows.Close()

	for rows.Next() {
		var id int64
		var endDate string
		if err := rows.Scan(&id, &endDate); err != nil {
			return fmt.Errorf("scan run for status migration: %w", err)
		}

		status := "active"
		if endDate < now {
			status = "completed"
		}

		_, err = db.Exec(`UPDATE course_runs SET status = ? WHERE id = ?`, status, id)
		if err != nil {
			return fmt.Errorf("update run %d status: %w", id, err)
		}
	}

	return nil
}

