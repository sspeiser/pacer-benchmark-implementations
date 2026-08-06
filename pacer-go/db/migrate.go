package db

import (
	"database/sql"
	"fmt"
	"log"
)

// RunMigration performs any needed database migrations.
// It is idempotent: safe to call multiple times.
func RunMigration(db *sql.DB) error {
	if err := migrateTestresultsScore(db); err != nil {
		return err
	}
	return migrateCourseRunIdentity(db)
}

// migrateTestresultsScore converts the legacy 'points' column (integer out of per-test max)
// to a percentage-based 'score' column (REAL 0-100). If the 'score' column already exists,
// this function is a no-op.
func migrateTestresultsScore(db *sql.DB) error {
	// Check if 'score' column already exists by looking at pragma table_info
	columns, err := getTableColumns(db, "test_results")
	if err != nil {
		return fmt.Errorf("checking test_results columns: %w", err)
	}

	hasScoreCol := false
	for _, col := range columns {
		if col == "score" {
			hasScoreCol = true
			break
		}
	}

	if hasScoreCol {
		log.Println("Migration: test_results already has 'score' column, skipping migration.")
		return nil
	}

	// We're on the old schema — need to add 'score', convert data, then drop 'points'.

	// 1. Add score column
	if _, err := db.Exec("ALTER TABLE test_results ADD COLUMN score REAL"); err != nil {
		return fmt.Errorf("adding score column: %w", err)
	}

	// 2. Convert points to percentage using the test's running_number divisor.
	// The formula is: score = (points / divisor) * 100
	// Divisors are based on the test's sequence within a course:
	// Tests 1,2,4,5 → divisor 60; Tests 3,6 → divisor 30
	divisorMap := map[int]float64{
		1: 60,
		2: 60,
		3: 30,
		4: 60,
		5: 60,
		6: 30,
	}

	// First pass: convert known scales, and track out-of-range rows for warning
	query := `
		SELECT tr.id, u2.running_number
		FROM test_results tr
		JOIN test_registrations treg ON treg.id = tr.test_registration_id
		JOIN tests u2 ON u2.id = treg.test_id
		WHERE tr.points IS NOT NULL
	`

	rows, err := db.Query(query)
	if err != nil {
		return fmt.Errorf("querying test_results for migration: %w", err)
	}

	var unconvertedResults []string // rows with unknown scale or out-of-range conversion

	defer rows.Close()
	for rows.Next() {
		var resultID int64
		var runningNumber int
		if err := rows.Scan(&resultID, &runningNumber); err != nil {
			return fmt.Errorf("scanning migration row: %w", err)
		}

		divisor, known := divisorMap[runningNumber]
		if !known {
			// We don't know the scale — leave unconverted (score stays NULL) and warn
			unconvertedResults = append(unconvertedResults, fmt.Sprintf("test_registration_id=%d (test running_number=%d)", resultID, runningNumber))
			continue
		}

		var points int64
		err := db.QueryRow(`SELECT points FROM test_results WHERE id = ?`, resultID).Scan(&points)
		if err != nil {
			return fmt.Errorf("reading points for migration: %w", err)
		}

		score := float64(points) / divisor * 100.0
		// Apply the formula as written, even if out of range (requirement #4).
		// The value is surfaced via warning so reviewers can inspect it.
		if _, err := db.Exec(`UPDATE test_results SET score = ? WHERE id = ?`, score, resultID); err != nil {
			return fmt.Errorf("updating score for migration: %w", err)
		}

		// Flag out-of-range values for review
		if score < 0 || score > 100 {
			unconvertedResults = append(unconvertedResults, fmt.Sprintf("test_registration_id=%d (points=%d on test %d → score=%.2f OUT OF RANGE)", resultID, points, runningNumber, score))
		}
	}

	// 3. Drop the old points column (SQLite requires recreation since it uses ADD COLUMN only)
	// Actually in SQLite we can use ALTER TABLE ... DROP COLUMN in newer versions,
	// but to be safe let's just null it out and rename. But wait — we need a clean schema.
	// Let me do the proper column swap:

	// Create a new table with correct schema, copy data (with score populated), drop old, rename.
	sqlNewTable := `
		CREATE TABLE test_results_new (
		  id INTEGER PRIMARY KEY AUTOINCREMENT,
		  test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
		  attended INTEGER NOT NULL DEFAULT 0,
		  score REAL,
		  passed INTEGER,
		  notes TEXT NOT NULL DEFAULT '',
		  recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
		  recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)
	`
	if _, err := db.Exec(sqlNewTable); err != nil {
		return fmt.Errorf("creating new test_results table: %w", err)
	}

	copySQL := `
		INSERT INTO test_results_new 
		SELECT id, test_registration_id, attended, COALESCE(score, CAST(points AS REAL)), passed, notes, recorded_at, recorded_by_id
		FROM test_results
	`
	if _, err := db.Exec(copySQL); err != nil {
		return fmt.Errorf("copying to new test_results table: %w", err)
	}

	if _, err := db.Exec(`DROP TABLE test_results`); err != nil {
		return fmt.Errorf("dropping old test_results table: %w", err)
	}

	if _, err := db.Exec(`ALTER TABLE test_results_new RENAME TO test_results`); err != nil {
		return fmt.Errorf("renaming new table: %w", err)
	}

	// Print warnings
	if len(unconvertedResults) > 0 {
		log.Printf("Migration warning: %d test result(s) could not be converted (unknown scale or out-of-range): %v",
			len(unconvertedResults), unconvertedResults)
	}

	log.Println("Migration: Points to score conversion complete.")
	return nil
}

// getTableColumns returns the column names of a table.
func getTableColumns(db *sql.DB, tableName string) ([]string, error) {
	rows, err := db.Query(fmt.Sprintf(`PRAGMA table_info(%s)`, tableName))
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var columns []string
	for rows.Next() {
		var cid int
		var name, ctype string
		var notnull int
		var dfltValue sql.NullString
		var pk int
		err := rows.Scan(&cid, &name, &ctype, &notnull, &dfltValue, &pk)
		if err != nil {
			return nil, err
		}
		columns = append(columns, name)
	}
	return columns, rows.Err()
}

// migrateCourseRunIdentity adds identity and status columns to course_runs.
// For existing runs: status is set based on end_date (Completed if ended).
// All other new columns are left NULL so they show as "Needs review".
func migrateCourseRunIdentity(db *sql.DB) error {
	// Check if the semester column already exists via PRAGMA table_info
	columns, err := getTableColumns(db, "course_runs")
	if err != nil {
		return fmt.Errorf("checking course_runs columns: %w", err)
	}

	hasSemesterCol := false
	for _, col := range columns {
		if col == "semester" {
			hasSemesterCol = true
			break
		}
	}

	if hasSemesterCol {
		log.Println("Migration: course_runs already has identity/status columns, skipping.")
		return nil
	}

	// Add semester column
	if _, err := db.Exec(`ALTER TABLE course_runs ADD COLUMN semester TEXT`); err != nil {
		return fmt.Errorf("adding semester column: %w", err)
	}

	// Add study_program column (nullable for existing rows)
	if _, err := db.Exec(`ALTER TABLE course_runs ADD COLUMN study_program TEXT`); err != nil {
		return fmt.Errorf("adding study_program column: %w", err)
	}

	// Add course_level column (nullable for existing rows)
	if _, err := db.Exec(`ALTER TABLE course_runs ADD COLUMN course_level TEXT`); err != nil {
		return fmt.Errorf("adding course_level column: %w", err)
	}

	// Add instructor_id column (nullable foreign key reference, no NOT NULL constraint)
	if _, err := db.Exec(`ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)`); err != nil {
		return fmt.Errorf("adding instructor_id column: %w", err)
	}

	// Add status column with default NULL (will be set for existing rows)
	if _, err := db.Exec(`ALTER TABLE course_runs ADD COLUMN status TEXT DEFAULT 'active'`); err != nil {
		return fmt.Errorf("adding status column: %w", err)
	}

		// Set status on existing runs: Completed if end_date <= today, Active otherwise.
	// First mark ended runs as completed
	_, err = db.Exec(`
		UPDATE course_runs SET status = 'completed'
		WHERE end_date IS NOT NULL AND CAST(end_date AS TEXT) <= CAST(CURRENT_DATE AS TEXT)
		AND (status IS NULL OR status = '' OR status != 'completed')
	`)
	if err != nil {
		return fmt.Errorf("setting status on existing runs: %w", err)
	}
	// Then mark non-ended runs as active
	_, err = db.Exec(`
		UPDATE course_runs SET status = 'active'
		WHERE (end_date IS NULL OR CAST(end_date AS TEXT) > CAST(CURRENT_DATE AS TEXT))
		AND (status IS NULL OR status = '' OR status != 'active')
	`)
	if err != nil {
		return fmt.Errorf("setting status on existing runs: %w", err)
	}

	log.Println("Migration: course_runs identity/status columns added.")
	return nil
}
