package db

import (
	"database/sql"
	"fmt"
	"log"
)

// MigrateScoreToPercentage converts raw points to percentages for existing results.
func MigrateScoreToPercentage(db *sql.DB) error {
	// 1. Ensure migrations table exists
	_, err := db.Exec(`CREATE TABLE IF NOT EXISTS migrations (id TEXT PRIMARY KEY, applied_at DATETIME DEFAULT CURRENT_TIMESTAMP)`)
	if err != nil {
		return fmt.Errorf("create migrations table: %w", err)
	}

	// 2. Check if migration has already been applied
	var applied int
	err = db.QueryRow(`SELECT COUNT(*) FROM migrations WHERE id = 'score_to_percentage'`).Scan(&applied)
	if err != nil {
		return fmt.Errorf("check migration: %w", err)
	}
	if applied > 0 {
		return nil
	}

	log.Println("Applying migration: score_to_percentage")

	// 3. Handle column rename if necessary
	// We check if 'points' exists by querying the table info
	var exists bool
	rows, err := db.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return fmt.Errorf("table_info: %w", err)
	}
	for rows.Next() {
		var cid int
		var name string
		var dtype string
		var notnull int
		var dflt interface{}
		var pk int
		rows.Scan(&cid, &name, &dtype, &notnull, &dflt, &pk)
		if name == "points" {
			exists = true
			break
		}
	}
	rows.Close()

	if exists {
		_, err = db.Exec(`ALTER TABLE test_results RENAME COLUMN points TO score`)
		if err != nil {
			return fmt.Errorf("rename column: %w", err)
		}
		log.Println("Renamed column 'points' to 'score'")
	}

	// 4. Perform conversion of existing data
	type ResultToConvert struct {
		ID           int64
		RunningNumber int
		Points       sql.NullFloat64
	}

	rows, err = db.Query(`
		SELECT tr.id, t.running_number, tr.score
		FROM test_results tr
		JOIN test_registrations reg ON tr.test_registration_id = reg.id
		JOIN tests t ON reg.test_id = t.id
	`)
	if err != nil {
		return fmt.Errorf("fetch results for conversion: %w", err)
	}
	defer rows.Close()

	var toConvert []ResultToConvert
	for rows.Next() {
		var r ResultToConvert
		if err := rows.Scan(&r.ID, &r.RunningNumber, &r.Points); err != nil {
			return fmt.Errorf("scan result: %w", err)
		}
		toConvert = append(toConvert, r)
	}

	for _, r := range toConvert {
		if !r.Points.Valid {
			continue
		}

		var divisor float64
		switch r.RunningNumber {
		case 1, 2, 4, 5:
			divisor = 60
		case 3, 6:
			divisor = 30
		default:
			log.Printf("Warning: result %d (test #%d) has no known scale; skipping conversion", r.ID, r.RunningNumber)
			continue
		}

		percentage := (r.Points.Float64 / divisor) * 100

		if percentage < 0 || percentage > 100 {
			log.Printf("Warning: result %d (test #%d) converts to out-of-range value %.2f; storing as is", r.ID, r.RunningNumber, percentage)
		}

		_, err = db.Exec(`UPDATE test_results SET score = ? WHERE id = ?`, percentage, r.ID)
		if err != nil {
			return fmt.Errorf("update result %d: %w", r.ID, err)
		}
	}

	// 5. Mark migration as applied
	_, err = db.Exec(`INSERT INTO migrations (id) VALUES ('score_to_percentage')`)
	if err != nil {
		return fmt.Errorf("mark migration applied: %w", err)
	}

	log.Println("Migration score_to_percentage completed successfully")
	return nil
}
