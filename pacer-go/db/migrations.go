package db

import (
	"database/sql"
	"log"
)

// testPointDivisors maps a test's position within its course (running_number)
// to the out-of scale its historical points values were recorded against.
// Tests 1, 2, 4 and 5 were graded out of 60; tests 3 and 6 out of 30.
var testPointDivisors = map[int]int{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// migratePointsToPercentage is a one-time historical migration that converts
// the legacy unscaled points values in test_results to percentages (0-100),
// stored in the new `percentage` column. It runs on every application start
// and is idempotent: a row is only converted while its points value is still
// set and its percentage is still null, and converted rows have their points
// value consumed (nulled) so it can never be converted twice.
//
// Rows whose test has no known scale are deliberately left unconverted and
// reported, and rows that convert to a value outside 0-100 are stored as the
// formula produces them (no clamping) and reported — both need manual review.
func migratePointsToPercentage(database *sql.DB) {
	cols, err := tableColumns(database, "test_results")
	if err != nil {
		log.Printf("migration: cannot inspect test_results: %v", err)
		return
	}
	if !cols["points"] {
		return // fresh database: created with the percentage column, nothing to do
	}
	if !cols["percentage"] {
		if _, err := database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
			log.Printf("migration: adding percentage column: %v", err)
			return
		}
	}

	rows, err := database.Query(`
		SELECT tr.id, tr.points, t.running_number, u.email
		FROM test_results tr
		JOIN test_registrations treg ON treg.id = tr.test_registration_id
		JOIN tests t ON t.id = treg.test_id
		JOIN users u ON u.id = treg.user_id
		WHERE tr.points IS NOT NULL AND tr.percentage IS NULL
		ORDER BY tr.id`)
	if err != nil {
		log.Printf("migration: querying test_results: %v", err)
		return
	}
	defer rows.Close()

	type pendingRow struct {
		id        int64
		points    int
		testNum   int
		userEmail string
	}
	var pending []pendingRow
	for rows.Next() {
		var p pendingRow
		if err := rows.Scan(&p.id, &p.points, &p.testNum, &p.userEmail); err != nil {
			log.Printf("migration: scanning test_results: %v", err)
			return
		}
		pending = append(pending, p)
	}

	converted := 0
	for _, p := range pending {
		divisor, ok := testPointDivisors[p.testNum]
		if !ok {
			log.Printf("MIGRATION WARNING: test_results id=%d (user=%s, test #%d): %d points cannot be converted — test #%d has no known scale; left unconverted, needs manual review",
				p.id, p.userEmail, p.testNum, p.points, p.testNum)
			continue
		}
		pct := float64(p.points) * 100.0 / float64(divisor)
		if pct < 0 || pct > 100 {
			log.Printf("MIGRATION WARNING: test_results id=%d (user=%s, test #%d): %d points converts to %v, which is outside 0-100; stored as-is, needs manual review",
				p.id, p.userEmail, p.testNum, p.points, pct)
		}
		if _, err := database.Exec(
			`UPDATE test_results SET percentage = ?, points = NULL WHERE id = ?`,
			pct, p.id,
		); err != nil {
			log.Printf("migration: converting test_results id=%d: %v", p.id, err)
			continue
		}
		converted++
	}
	log.Printf("migration: converted %d test result(s) from points to percentage", converted)
}

// tableColumns returns the set of column names of a table.
func tableColumns(database *sql.DB, table string) (map[string]bool, error) {
	rows, err := database.Query(`PRAGMA table_info(` + table + `)`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	cols := make(map[string]bool)
	for rows.Next() {
		var cid int
		var name, ctype string
		var notnull int
		var dflt sql.NullString
		var pk int
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			return nil, err
		}
		cols[name] = true
	}
	return cols, rows.Err()
}
