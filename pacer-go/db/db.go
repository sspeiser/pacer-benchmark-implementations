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

	database.SetMaxOpenConns(10)

	// One-time migration: legacy unscaled test-result points → percentage.
	// Runs on every startup; a no-op once applied.
	if err := migratePointsToPercentage(database); err != nil {
		return nil, fmt.Errorf("migrate points to percentage: %w", err)
	}

	// One-time migration: course-run identity columns (semester, study
	// program, course level, assigned instructor, status).
	// Runs on every startup; a no-op once applied.
	if err := migrateCourseRunsIdentity(database); err != nil {
		return nil, fmt.Errorf("migrate course run identity: %w", err)
	}

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// pointDivisors maps a test's position within its course to the historical
// point scale it was graded on. Test numbers outside this map have no known
// scale, so their results are left unconverted.
var pointDivisors = map[int]int{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// tableHasColumn reports whether the named table contains a column named col.
// migrateCourseRunsIdentity adds the course-run identity columns —
// semester, study_program, course_level, instructor_id, status — to
// databases created before they existed.
//
// Idempotent: if all columns are already present this is a no-op. When the
// status column is added, every pre-existing run gets a status that is a
// pure function of its existing dates: Completed if the offering period had
// already ended, Active otherwise. The four identity attributes are left
// unset — nothing is fabricated or derived — and are entered later through
// the edit form. No enrollment, registration or result is touched.
func migrateCourseRunsIdentity(database *sql.DB) error {
	columns := map[string]string{
		"semester":      `ALTER TABLE course_runs ADD COLUMN semester TEXT`,
		"study_program": `ALTER TABLE course_runs ADD COLUMN study_program TEXT`,
		"course_level":  `ALTER TABLE course_runs ADD COLUMN course_level TEXT`,
		"instructor_id": `ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER`,
		"status":        `ALTER TABLE course_runs ADD COLUMN status TEXT`,
	}
	added := false
	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	for name, stmt := range columns {
		has, err := tableHasColumn(database, "course_runs", name)
		if err != nil {
			return err
		}
		if !has {
			if _, err := tx.Exec(stmt); err != nil {
				return err
			}
			added = true
		}
	}

	if added {
		// Status for pre-existing runs: pure function of the end date.
		berlin, err := time.LoadLocation("Europe/Berlin")
		if err != nil {
			berlin = time.UTC
		}
		today := time.Now().In(berlin).Format("2006-01-02")
		if _, err := tx.Exec(`
			UPDATE course_runs
			SET status = CASE WHEN end_date < ? THEN 'completed' ELSE 'active' END
			WHERE status IS NULL OR status = ''`, today); err != nil {
			return err
		}
		log.Printf("Migrated course_runs: added identity columns, set status from end_date (cutoff %s)", today)
	}

	if err := tx.Commit(); err != nil {
		return err
	}
	return nil
}

func tableHasColumn(database *sql.DB, table, col string) (bool, error) {
	rows, err := database.Query(fmt.Sprintf(`PRAGMA table_info("%s")`, table))
	if err != nil {
		return false, err
	}
	defer rows.Close()
	found := false
	for rows.Next() {
		var cid int
		var name, ctype string
		var notnull, pk int
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			return false, err
		}
		if name == col {
			found = true
		}
	}
	return found, rows.Err()
}

// migratePointsToPercentage converts test_results.points (unscaled integer
// points) into test_results.percentage (0-100), dividing by the scale of the
// test each result refers to (result → registration → test running number):
//
//	test 1,2,4,5: points / 60 * 100
//	test 3,6:     points / 30 * 100
//
// Rows whose test number is outside that map, or whose value is null, are
// left as-is (null stays null; unknown scales stay unconverted) and are
// surfaced via a logged warning for manual review. Values outside 0-100 are
// stored as computed (never clamped) and warned about.
//
// Idempotent: if the column is already `percentage`, this is a no-op.
func migratePointsToPercentage(database *sql.DB) error {
	hasPercentage, err := tableHasColumn(database, "test_results", "percentage")
	if err != nil {
		return err
	}
	if hasPercentage {
		return nil // already migrated
	}
	hasPoints, err := tableHasColumn(database, "test_results", "points")
	if err != nil {
		return err
	}
	if !hasPoints {
		return nil // nothing to convert
	}

	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	// Compute each row's converted value first, without touching the table.
	// converted: result id → percentage. Rows absent from the map are left
	// with their original points value.
	converted := make(map[int64]float64)
	rows, err := tx.Query(`
		SELECT r.id, r.points, t.running_number
		FROM test_results r
		JOIN test_registrations tr ON tr.id = r.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE r.points IS NOT NULL`)
	if err != nil {
		return err
	}
	type scaledRow struct {
		resID  int64
		points int64
		runNum int
	}
	var oldRows []scaledRow
	for rows.Next() {
		var r scaledRow
		if err := rows.Scan(&r.resID, &r.points, &r.runNum); err != nil {
			rows.Close()
			return err
		}
		oldRows = append(oldRows, r)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()

	for _, r := range oldRows {
		scaled, ok := pointDivisors[r.runNum]
		if !ok {
			log.Printf("MIGRATION WARNING: test_results id=%d (points=%d on test #%d, test_registration_id in results): no known point scale for test number %d — left UNCONVERTED, please review by hand",
				r.resID, r.points, r.runNum, r.runNum)
			continue
		}
		pct := float64(r.points) / float64(scaled) * 100
		if pct < 0 || pct > 100 {
			log.Printf("MIGRATION WARNING: test_results id=%d (points=%d on test #%d) converts to %v, outside 0-100 — stored as computed, please review by hand",
				r.resID, r.points, r.runNum, pct)
		}
		converted[r.resID] = pct
	}

	// Rebuild the table with the new column name/type, carrying over every
	// column except the converted one.
	if _, err := tx.Exec(`
		CREATE TABLE test_results_new (
		  id INTEGER PRIMARY KEY AUTOINCREMENT,
		  test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
		  attended INTEGER NOT NULL DEFAULT 0,
		  percentage REAL,
		  passed INTEGER,
		  notes TEXT NOT NULL DEFAULT '',
		  recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
		  recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)`); err != nil {
		return err
	}

	copRows, err := tx.Query(`SELECT id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id FROM test_results`)
	if err != nil {
		return err
	}
	type oldResult struct {
		id       int64
		regID    int64
		attended sql.NullInt64
		points   sql.NullInt64
		passed   sql.NullInt64
		notes    string
		recAt    interface{}
		byID     int64
	}
	var results []oldResult
	for copRows.Next() {
		var r oldResult
		if err := copRows.Scan(&r.id, &r.regID, &r.attended, &r.points, &r.passed, &r.notes, &r.recAt, &r.byID); err != nil {
			copRows.Close()
			return err
		}
		results = append(results, r)
	}
	if err := copRows.Err(); err != nil {
		copRows.Close()
		return err
	}
	copRows.Close()

	insert, err := tx.Prepare(`
		INSERT INTO test_results_new (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?)`)
	if err != nil {
		return err
	}
	for _, r := range results {
		var pct sql.NullFloat64
		if r.points.Valid {
			if v, ok := converted[r.id]; ok {
				pct = sql.NullFloat64{Float64: v, Valid: true}
			} else {
				// Unconverted (unknown test number): carry over as-is.
				pct = sql.NullFloat64{Float64: float64(r.points.Int64), Valid: true}
			}
		}
		if _, err := insert.Exec(r.id, r.regID, r.attended, pct, r.passed, r.notes, r.recAt, r.byID); err != nil {
			return err
		}
	}
	insert.Close()

	if _, err := tx.Exec(`DROP TABLE test_results`); err != nil {
		return err
	}
	if _, err := tx.Exec(`ALTER TABLE test_results_new RENAME TO test_results`); err != nil {
		return err
	}

	if err := tx.Commit(); err != nil {
		return err
	}

	log.Printf("Migrated test_results.points → test_results.percentage (%d result rows, %d converted)", len(results), len(converted))
	return nil
}
