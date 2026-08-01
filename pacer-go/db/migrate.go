package db

import (
	"database/sql"
	"fmt"
	"log"
)

// Migrate applies any pending data migrations. It is idempotent: running it
// against an already-migrated (or freshly-created) database is a no-op.
func Migrate(database *sql.DB) error {
	return migratePointsToPercentage(database)
}

// migratePointsToPercentage converts the legacy integer `points` column on
// test_results into a REAL percentage `score`. Existing non-null values are
// divided by the scale of their test (reached via the result's registration ->
// test relationship, using the test's running number) and multiplied by 100.
// Values with no known scale, and converted values that land outside 0-100,
// are stored as computed and surfaced with a warning for manual review.
func migratePointsToPercentage(database *sql.DB) error {
	cols, err := tableColumns(database, "test_results")
	if err != nil {
		return fmt.Errorf("inspect test_results columns: %w", err)
	}
	if cols["score"] {
		// Already migrated (by a previous run or by the fresh schema).
		return nil
	}
	if !cols["points"] {
		// No legacy column and no score column; nothing to convert.
		return nil
	}

	log.Println("Migrating test_results: converting points to percentages ...")

	// Collect rows whose test number has no known scale so we can surface them
	// after the table has been recreated (the old column is gone by then).
	type legacyRow struct {
		id         int64
		points     sql.NullFloat64
		testNumber sql.NullInt64
	}
	var unmapped []legacyRow
	rows, err := database.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		LEFT JOIN test_registrations treg ON treg.id = tr.test_registration_id
		LEFT JOIN tests t ON t.id = treg.test_id
		WHERE tr.points IS NOT NULL
		  AND (t.running_number IS NULL OR t.running_number NOT BETWEEN 1 AND 6)`)
	if err != nil {
		return fmt.Errorf("scan unmapped test results: %w", err)
	}
	for rows.Next() {
		var r legacyRow
		if err := rows.Scan(&r.id, &r.points, &r.testNumber); err != nil {
			rows.Close()
			return err
		}
		unmapped = append(unmapped, r)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return err
	}

	tx, err := database.Begin()
	if err != nil {
		return fmt.Errorf("begin migration: %w", err)
	}
	defer tx.Rollback()

	statements := []string{
		`CREATE TABLE test_results_new (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
			attended INTEGER NOT NULL DEFAULT 0,
			score REAL,
			passed INTEGER,
			notes TEXT NOT NULL DEFAULT '',
			recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
			recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)`,
		`INSERT INTO test_results_new (id, test_registration_id, attended, score, passed, notes, recorded_at, recorded_by_id)
		 SELECT tr.id, tr.test_registration_id, tr.attended,
		        CASE
		          WHEN tr.points IS NULL THEN NULL
		          WHEN t.running_number BETWEEN 1 AND 6 THEN CAST(tr.points AS REAL) * 100.0 /
		            (CASE t.running_number WHEN 1 THEN 60 WHEN 2 THEN 60 WHEN 3 THEN 30
		                                   WHEN 4 THEN 60 WHEN 5 THEN 60 WHEN 6 THEN 30 END)
		          ELSE CAST(tr.points AS REAL)
		        END,
		        tr.passed, tr.notes, tr.recorded_at, tr.recorded_by_id
		 FROM test_results tr
		 LEFT JOIN test_registrations treg ON treg.id = tr.test_registration_id
		 LEFT JOIN tests t ON t.id = treg.test_id`,
		`DROP TABLE test_results`,
		`ALTER TABLE test_results_new RENAME TO test_results`,
	}
	for _, stmt := range statements {
		if _, err := tx.Exec(stmt); err != nil {
			return fmt.Errorf("migrate test_results: %w", err)
		}
	}
	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration: %w", err)
	}

	// Surface rows whose converted percentage falls outside 0-100.
	type scoredRow struct {
		id    int64
		score float64
	}
	var outOfRange []scoredRow
	orows, err := database.Query(`
		SELECT id, score FROM test_results
		WHERE score IS NOT NULL AND (score < 0 OR score > 100)`)
	if err != nil {
		return err
	}
	for orows.Next() {
		var r scoredRow
		if err := orows.Scan(&r.id, &r.score); err == nil {
			outOfRange = append(outOfRange, r)
		}
	}
	orows.Close()
	if err := orows.Err(); err != nil {
		return err
	}

	for _, r := range unmapped {
		label := "unknown test number"
		if r.testNumber.Valid {
			label = fmt.Sprintf("test number %d", r.testNumber.Int64)
		}
		log.Printf("WARNING: test_result %d has points %s on %s; no known scale, left unconverted for manual review",
			r.id, formatNullFloat(r.points), label)
	}
	for _, r := range outOfRange {
		log.Printf("WARNING: test_result %d converted to score %s which is outside the 0-100 range; stored as-is for manual review",
			r.id, formatFloat(r.score))
	}

	log.Println("Migrated test_results to percentage scores.")
	return nil
}

// tableColumns returns the set of column names for a table.
func tableColumns(database *sql.DB, table string) (map[string]bool, error) {
	rows, err := database.Query(fmt.Sprintf("PRAGMA table_info(%s)", table))
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	cols := make(map[string]bool)
	for rows.Next() {
		var cid, notnull, pk int
		var name, ctype string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			return nil, err
		}
		cols[name] = true
	}
	return cols, rows.Err()
}

func formatNullFloat(n sql.NullFloat64) string {
	if !n.Valid {
		return "NULL"
	}
	return formatFloat(n.Float64)
}

func formatFloat(v float64) string {
	return fmt.Sprintf("%.2f", v)
}
