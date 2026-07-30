package db

import (
	"context"
	"database/sql"
	_ "embed"
	"fmt"
	"log"
	"math"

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

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// currentSchemaVersion returns the current schema version.
// Defaults to 1 if no record exists (fresh DB).
func currentSchemaVersion(ctx context.Context, db *sql.DB) (int, error) {
	var ver int
	err := db.QueryRowContext(ctx, "SELECT version FROM schema_version WHERE id = 1").Scan(&ver)
	if err == sql.ErrNoRows {
		return 1, nil
	}
	return ver, err
}

// setSchemaVersion updates the schema version.
func setSchemaVersion(ctx context.Context, db *sql.DB, ver int) error {
	_, err := db.ExecContext(ctx, "INSERT INTO schema_version (id, version) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET version = excluded.version", ver)
	return err
}

// migrateTestResultsFromPointsToPercentage runs the one-time migration:
// converts integer 'points' values to percentages based on test running_number.
func migrateTestResultsFromPointsToPercentage(ctx context.Context, db *sql.DB) error {
	// Select rows where points is non-null and has an associated test with a known scale.
	rows, err := db.QueryContext(ctx, `
		SELECT tr.id, t.running_number, tr.points
		FROM test_results tr
		JOIN test_registrations tre ON tre.id = tr.test_registration_id
		JOIN tests t ON t.id = tre.test_id
		WHERE tr.points IS NOT NULL
		ORDER BY tr.id
	`)
	if err != nil {
		return fmt.Errorf("migration query: %w", err)
	}
	defer rows.Close()

	var warned, migrated int
	for rows.Next() {
		var regID int64
		var runningNumber float64
		var points sql.NullFloat64
		if err := rows.Scan(&regID, &runningNumber, &points); err != nil {
			continue
		}

		divisor := divisorForRunningNumber(int(runningNumber))
		if divisor == 0 {
			log.Printf("MIGRATION: test_results.id=%d has test running_number=%d with no known scale — leaving points=%s unconverted", regID, int(runningNumber), formatFloatNull(points))
			warned++
			continue
		}

		percentage := points.Float64 / divisor * 100.0
		if _, err := db.ExecContext(ctx, `UPDATE test_results SET points = ? WHERE test_registration_id = ?`, percentage, regID); err != nil {
			return fmt.Errorf("migration update row %d: %w", regID, err)
		}
		migrated++
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("migration iterate: %w", err)
	}

	log.Printf("MIGRATION: converted %d test_results to percentage; %d skipped (no known scale)", migrated, warned)
	return nil
}

// divisorForRunningNumber returns the divisor for a given test running_number.
// Tests 1-6 have known scales; everything else returns 0 (unmigratable).
func divisorForRunningNumber(runningNumber int) float64 {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return 0 // unknown scale — do not guess
	}
}

// formatFloatNull returns the string representation of a NullFloat64 value.
func formatFloatNull(v sql.NullFloat64) string {
	if !v.Valid {
		return "NULL"
	}
	f := v.Float64
	if f == math.Trunc(f) {
		return fmt.Sprintf("%.0f", f)
	}
	return fmt.Sprintf("%.2f", f)
}

// RunMigrations applies all pending schema migrations.
func RunMigrations(ctx context.Context, db *sql.DB) error {
	ver, err := currentSchemaVersion(ctx, db)
	if err != nil {
		return fmt.Errorf("get schema version: %w", err)
	}

	switch ver {
	case 1:
		if err := migrateTestResultsFromPointsToPercentage(ctx, db); err != nil {
			return fmt.Errorf("migration v1→v2: %w", err)
		}
		if err := setSchemaVersion(ctx, db, 2); err != nil {
			return fmt.Errorf("set schema version to 2: %w", err)
		}
	case 2:
		// Already migrated.
	default:
		log.Printf("UNKNOWN schema version: %d — skipping migrations", ver)
	}

	return nil
}
