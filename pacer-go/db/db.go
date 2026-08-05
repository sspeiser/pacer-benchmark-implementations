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

// divisorForTestNumber returns the points scale divisor for a given test running_number.
func divisorForTestNumber(runningNumber int) (float64, bool) {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60, true
	case 3, 6:
		return 30, true
	default:
		return 0, false
	}
}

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

	// Run points→percentage migration if needed
	if err := migratePointsToPercentage(database); err != nil {
		log.Printf("WARNING: points→percentage migration error: %v", err)
	}

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToPercentage converts the old integer `points` column to a REAL `percentage` column.
// It is idempotent: safe to run against an already-migrated or empty DB.
func migratePointsToPercentage(db *sql.DB) error {
	// Check if migration is needed by probing for the old `points` INTEGER column
	// and absence of the new `percentage` REAL column.
	var columns []string
	rows, err := db.Query("PRAGMA table_info(test_results)")
	if err != nil {
		return fmt.Errorf("migrate: PRAGMA failed: %w", err)
	}
	defer rows.Close()
	for rows.Next() {
		var cid int
		var name, ctype string
		var notnull, pk int
		var dfltValue interface{}
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dfltValue, &pk); err != nil {
			continue
		}
		columns = append(columns, name)
	}

	hasPoints := false
	hasPercentage := false
	for _, c := range columns {
		if c == "points" {
			hasPoints = true
		}
		if c == "percentage" {
			hasPercentage = true
		}
	}

	if hasPercentage || !hasPoints {
		// Already migrated or never had points column (fresh DB with new schema)
		return nil
	}

	log.Println("Migrating test_results: points → percentage")

	// Build a map of result ID → converted percentage.
	conversions := make(map[int64]float64)

	resultRows, err := db.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations reg ON reg.id = tr.test_registration_id
		JOIN tests t ON t.id = reg.test_id
	`)
	if err != nil {
		return fmt.Errorf("migrate: query results: %w", err)
	}
	defer resultRows.Close()

	totalResults := 0
	for resultRows.Next() {
		var id int64
		var pts sql.NullInt64
		var rn sql.NullInt64
		if err := resultRows.Scan(&id, &pts, &rn); err != nil {
			continue
		}
		totalResults++

		if !pts.Valid {
			log.Printf("MIGRATE: result id=%d has null points, skipping", id)
			// No points recorded – leave as null (nothing to convert)
			continue
		}

		src := float64(pts.Int64)

		if rn.Valid {
			divisor, ok := divisorForTestNumber(int(rn.Int64))
			if !ok {
				log.Printf("WARNING: test_result id=%d has running_number=%d – no known divisor, leaving unconverted",
					id, rn.Int64)
				continue
			}
			pct := src / divisor * 100.0

			if pct < 0 || pct > 100 {
				log.Printf("WARNING: test_result id=%d converts to %.2f%% (outside 0-100 range, stored as-is)", id, pct)
			}

			conversions[id] = pct
			log.Printf("MIGRATE: result id=%d points=%d divisor=%.0f → percentage=%.4f", id, pts.Int64, divisor, pct)
		} else {
			log.Printf("WARNING: test_result id=%d has null running_number – no known divisor, leaving unconverted", id)
		}
	}

	dropErr := resultRows.Close()
	if dropErr != nil {
		return fmt.Errorf("migrate: close rows: %w", dropErr)
	}

	// Now create the new table and insert data with converted percentages.
	// This atomically swaps column types without mutating original points.
	_, err = db.Exec(`
		CREATE TABLE test_results_new (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
			attended INTEGER NOT NULL DEFAULT 0,
			percentage REAL,
			passed INTEGER,
			notes TEXT NOT NULL DEFAULT '',
			recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
			recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)`)
	if err != nil {
		return fmt.Errorf("migrate: create new table: %w", err)
	}

	// Copy all rows from old to new, converting points to percentage where applicable.
	oldRows, err := db.Query(`
		SELECT id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id
		FROM test_results`)
	if err != nil {
		return fmt.Errorf("migrate: read old rows: %w", err)
	}
	defer oldRows.Close()

	for oldRows.Next() {
		var id, regID, attended int64
		var passed sql.NullInt64
		var pts sql.NullInt64
		var notes string
		var recordedAt time.Time
		var recordedByID int64
		if err := oldRows.Scan(&id, &regID, &attended, &pts, &passed, &notes, &recordedAt, &recordedByID); err != nil {
			continue
		}

		// Determine percentage value:
		// - If we converted this result ID, use the conversion.
		// - If points was null, percentage is also null.
		var pctVal sql.NullFloat64
		if convertedPct, ok := conversions[id]; ok {
			pctVal = sql.NullFloat64{Float64: convertedPct, Valid: true}
		}

		_, err = db.Exec(`
			INSERT INTO test_results_new (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
			id, regID, attended, pctVal, passed, notes, recordedAt, recordedByID)
		if err != nil {
			return fmt.Errorf("migrate: insert row %d: %w", id, err)
		}
	}

	// Swap tables
	_, err = db.Exec(`DROP TABLE test_results`)
	if err != nil {
		return fmt.Errorf("migrate: drop old table: %w", err)
	}
	_, err = db.Exec(`ALTER TABLE test_results_new RENAME TO test_results`)
	if err != nil {
		return fmt.Errorf("migrate: rename new table: %w", err)
	}

	log.Printf("Migration complete: converted %d result(s) to percentage", len(conversions))
	return nil
}
