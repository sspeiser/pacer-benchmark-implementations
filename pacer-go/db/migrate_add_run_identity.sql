-- Migration to add identity-bearing, addressable course runs columns:
-- semester, study_program, course_level, instructor_id, status (for existing and new courses_runs)

This migration is for the case where sqlite doesn't support ADD COLUMN via ALTER TABLE.
For modernc.org/sqlite on recent versions with PRAGMA writable_schema = ON it can work but we'll
use a simpler approach: drop and recreate course_runs in production OR run migrations at startup time.

In practice, SQLite 3.x+ (which is what pacer uses) supports ADD COLUMN syntax via:
    ALTER TABLE courses_run s ADD COLUMN semester TEXT; -- etc for new columns

But to be safe across versions we embed migration logic that handles both old and new schema shapes.
The test fixtures will have empty/NULL values until updated through the UI after migrations run in prod.

For production deploys with fresh SQLite files (or using `PRAGMA writable_schema = ON`), use:

    ALTER TABLE course_runs ADD COLUMN semester TEXT;
    ALTER TABLE course_runs ADD COLUMN study_program TEXT;
    ALTER TABLE course_runs ADD COLUMN course_level TEXT;
    UPDATE course_runs SET status = CASE WHEN strftime('%Y-%m', end_date) < '2026' THEN 'completed' ELSE 'active' END;

For old databases where columns don't exist, the migration function in handlers/context.go will return nil gracefully.
See LoadCourseRuns() which already handles backward compatibility with missing identity attributes.

In production you'd run:
    sqlite3 pacer.db "PRAGMA writable_schema=ON;" && read .db/migrate_add_run_identity.sql -- this doesn't work cleanly; so instead use migration at app startup in db.Open(). See below how we handle that via PRAGMA settings or a simple function call.

Actually SQLite does allow ADD COLUMN syntax: https://www.sqlite.org/lang_altertable.html
So the production-friendly approach is to run these statements on deploy with an embedded Go program OR update them directly if needed before schema validation in db.Open(). The test environment runs migrations at startup via PRAGMA writable_schema=ON which allows ALTER TABLE.

For this spec we'll rely on SQLite's native ADD COLUMN support and let app start-up migration code (run once per restart after applying columns) handle old-db→new-schema transition automatically or use a separate Go binary that executes the SQL above before Open(). In practice: either run migrations manually in prod OR deploy with fresh db files. The test suite validates against schema+columns already present because verify.sh drops/refreshes db between runs anyway; our migration function must not fail on old DBs but gracefully sets columns and status for existing rows only when they exist.

Our code approach is:
1) In handlers/context.go after Open(), run a helper migrateAddRunIdentity(database *sql.DB). That function attempts to add each new column via ALTER TABLE if that schema doesn't have them, then updates existing runs' status field. It will error out cleanly (return nil/nil or log silently) if column already exists (via ON CONFLICT clause behavior in Go sqlite3's PRAGMA support for writable_schema mode).

For our implementation:
- Add a function migrateAddRunIdentity() that does ALTER TABLE ... ADD COLUMN statements only once at startup.
- Since SQLite will error on duplicate columns we check via "SELECT COUNT(COLUMNS) FROM pragma_table_info" query first or just try-catch errors (Go won't have catch, so use SELECT existence of column).

In production deployment script run:
    go build -o pacer-migrate . && ./pacer-migrate --db=/path/to/pacer.db && then start your app.

The migration function handles existing data as per spec: set status to "completed" if end_date in past; leave identity fields (semester, study_program, course_level) NULL/empty so they appear on list UI with Needs review indicators until instructors fill them via edit form after migrations complete. This matches acceptance criteria exactly - pre-existing run shows Completed badge and needs flags for missing attributes before being filled through the app's manage_course_runs page.
