package db

import (
	"database/sql"
	"testing"
)

// dropCourseRunsToOldShape rebuilds course_runs in its pre-identity shape so
// the migration can be exercised against old-shape data (the normal case).
func dropCourseRunsToOldShape(t *testing.T, database *sql.DB) {
	t.Helper()
	if _, err := database.Exec(`DROP TABLE course_runs`); err != nil {
		t.Fatalf("drop course_runs: %v", err)
	}
	if _, err := database.Exec(`
		CREATE TABLE course_runs (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			course_id INTEGER NOT NULL,
			title TEXT NOT NULL,
			start_date TEXT NOT NULL,
			end_date TEXT NOT NULL,
			weeks INTEGER NOT NULL DEFAULT 12,
			excluded_weeks TEXT NOT NULL DEFAULT '[]',
			test_date_count INTEGER NOT NULL DEFAULT 6,
			enrollment_open INTEGER NOT NULL DEFAULT 1
		)`); err != nil {
		t.Fatalf("create old course_runs: %v", err)
	}
}

func TestMigrateCourseRunIdentity(t *testing.T) {
	database := openTestDB(t)

	if _, err := database.Exec(`INSERT INTO courses (title, slug) VALUES ('Course', 'course')`); err != nil {
		t.Fatalf("insert course: %v", err)
	}

	dropCourseRunsToOldShape(t, database)

	// One run whose offering period has ended, one still in the future.
	if _, err := database.Exec(`
		INSERT INTO course_runs (course_id, title, start_date, end_date) VALUES
			(1, 'Summer 2026', '2026-01-01', '2026-07-01'),
			(1, 'Fall 2026',   '2026-08-01', '2027-01-01')`); err != nil {
		t.Fatalf("insert runs: %v", err)
	}

	if err := MigrateCourseRunIdentity(database); err != nil {
		t.Fatalf("migration failed: %v", err)
	}

	type runRow struct {
		title        string
		semester     string
		studyProgram string
		courseLevel  string
		instructor   sql.NullInt64
		status       string
	}
	runs := map[string]runRow{}
	rows, err := database.Query(`
		SELECT title, semester, study_program, course_level, instructor_id, status FROM course_runs`)
	if err != nil {
		t.Fatalf("query runs: %v", err)
	}
	defer rows.Close()
	for rows.Next() {
		var r runRow
		if err := rows.Scan(&r.title, &r.semester, &r.studyProgram, &r.courseLevel, &r.instructor, &r.status); err != nil {
			t.Fatalf("scan run: %v", err)
		}
		runs[r.title] = r
	}

	summer, ok := runs["Summer 2026"]
	if !ok {
		t.Fatal("summer run missing")
	}
	if summer.status != "completed" {
		t.Errorf("Summer 2026 status = %q, want completed", summer.status)
	}
	if summer.semester != "" || summer.studyProgram != "" || summer.courseLevel != "" {
		t.Errorf("Summer 2026 identity attributes should be left unset, got %+v", summer)
	}
	if summer.instructor.Valid {
		t.Errorf("Summer 2026 instructor should be unset, got %d", summer.instructor.Int64)
	}

	fall, ok := runs["Fall 2026"]
	if !ok {
		t.Fatal("fall run missing")
	}
	if fall.status != "active" {
		t.Errorf("Fall 2026 status = %q, want active", fall.status)
	}
	if fall.semester != "" || fall.studyProgram != "" || fall.courseLevel != "" {
		t.Errorf("Fall 2026 identity attributes should be left unset, got %+v", fall)
	}
	if fall.instructor.Valid {
		t.Errorf("Fall 2026 instructor should be unset, got %d", fall.instructor.Int64)
	}

	// The migration must not touch the title or any other pre-existing column.
	for _, r := range runs {
		if r.title == "" {
			t.Error("migration emptied a run title")
		}
	}

	// Idempotency: a second run changes nothing observable.
	if err := MigrateCourseRunIdentity(database); err != nil {
		t.Fatalf("second migration failed: %v", err)
	}
	rows2, err := database.Query(`SELECT title, semester, study_program, course_level, instructor_id, status FROM course_runs ORDER BY title`)
	if err != nil {
		t.Fatalf("query runs after second migration: %v", err)
	}
	defer rows2.Close()
	count := 0
	for rows2.Next() {
		var r runRow
		if err := rows2.Scan(&r.title, &r.semester, &r.studyProgram, &r.courseLevel, &r.instructor, &r.status); err != nil {
			t.Fatalf("scan run after second migration: %v", err)
		}
		if r != runs[r.title] {
			t.Errorf("second migration changed run %q: before=%+v after=%+v", r.title, runs[r.title], r)
		}
		count++
	}
	if count != 2 {
		t.Errorf("second migration changed row count: got %d, want 2", count)
	}
}

func TestMigrateCourseRunIdentityFreshSchemaIsNoop(t *testing.T) {
	database := openTestDB(t)
	// Fresh schema already has the identity columns; migration must be a no-op.
	if err := MigrateCourseRunIdentity(database); err != nil {
		t.Fatalf("migration failed on fresh schema: %v", err)
	}
	hasSemester, err := columnExists(database, "course_runs", "semester")
	if err != nil {
		t.Fatalf("columnExists: %v", err)
	}
	if !hasSemester {
		t.Error("semester column missing after migration on fresh schema")
	}
}
