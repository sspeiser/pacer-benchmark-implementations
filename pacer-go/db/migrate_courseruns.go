package db

import (
	"context"
	"database/sql"
	"log"
	"time"
)

// MigrateCourseRunIdentity is a one-time, idempotent migration that gives
// course runs their identity attributes (semester, study program, course
// level, assigned instructor) and a status.
//
// It is detected by the presence of the "semester" column, so it runs exactly
// once per database and is a no-op on already-migrated or freshly created
// databases.
//
// The migration:
//   - assigns every pre-existing run status "completed" if its end date has
//     already passed, otherwise "active" — a pure function of the run's
//     existing dates;
//   - leaves semester, study program, course level and instructor unset;
//     it fabricates no identity value, so every pre-existing run starts
//     with a "Needs review" indicator until a person completes it;
//   - leaves the title and all recorded results, registrations,
//     enrollments and participants untouched.
func MigrateCourseRunIdentity(ctx context.Context, database *sql.DB) error {
	var hasSemesterCol int
	err := database.QueryRowContext(ctx, `
		SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name = 'semester'`).
		Scan(&hasSemesterCol)
	if err != nil {
		return err
	}
	if hasSemesterCol > 0 {
		return nil // already migrated (or new database)
	}

	addColumnStatements := []string{
		`ALTER TABLE course_runs ADD COLUMN semester TEXT`,
		`ALTER TABLE course_runs ADD COLUMN study_program TEXT`,
		`ALTER TABLE course_runs ADD COLUMN course_level TEXT`,
		`ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id) ON DELETE SET NULL`,
		`ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'`,
	}
	for _, stmt := range addColumnStatements {
		if _, err := database.ExecContext(ctx, stmt); err != nil {
			return err
		}
	}

	// Runs whose offering period has already ended become "completed";
	// everything else stays "active" (the column default).
	berlin, err := time.LoadLocation("Europe/Berlin")
	if err != nil {
		berlin = time.UTC
	}
	today := time.Now().In(berlin).Format("2006-01-02")
	if _, err := database.ExecContext(ctx,
		`UPDATE course_runs SET status = 'completed' WHERE end_date < ?`, today); err != nil {
		return err
	}

	log.Printf("Migrated course_runs to identity-bearing entities")
	return nil
}
