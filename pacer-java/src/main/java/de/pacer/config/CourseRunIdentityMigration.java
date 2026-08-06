package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;

import javax.sql.DataSource;
import java.sql.*;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.Set;

/**
 * One-time migration: adds identity attributes (semester, study_program, course_level)
 * and status to existing course_runs records.
 *
 * - Adds the new columns if they don't exist (handles pre-existing columns safely).
 * - Sets status = 'completed' for runs whose end_date is in the past, 'active' otherwise.
 * - Leaves semester, studyProgram, courseLevel, instructorId null/empty for all existing runs.
 *
 * This is idempotent: running it again changes nothing observable because the marker table
 * prevents re-execution, and the column-creation logic skips existing columns.
 */
@Component
public class CourseRunIdentityMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);

    private static final String MIGRATION_MARKER_TABLE = "pacer_meta";
    private static final String MIGRATION_MARKER_KEY = "_course_run_identity_migration_v1";

    // Columns expected by the new entity fields (some may already exist from JPA)
    private static final Set<String> EXPECTED_COLUMNS = Set.of(
            "semester", "study_program", "course_level", "status"
    );

    private static final ZoneId ZONE = ZoneId.of("Europe/Berlin");

    private final DataSource dataSource;

    CourseRunIdentityMigration(DataSource dataSource) {
        this.dataSource = dataSource;
    }

    @Override
    public void run(String... args) throws Exception {
        log.info("Running course run identity migration...");

        try (Connection cx = dataSource.getConnection()) {
            if (migrationAlreadyDone(cx)) {
                log.info("Course run identity migration marker present -- skipping.");
                return;
            }

            // 1. Ensure all expected columns exist with sensible defaults.
            ensureColumns(cx);

            // 2. Set a proper status on every existing run.
            setStatusForExistingRuns(cx);

            writeMarker(cx);
            log.info("Course run identity migration complete.");
        }
    }

    /* ---- marker helpers (idempotent) ---- */

    private boolean migrationAlreadyDone(Connection cx) throws SQLException {
        try (Statement s = cx.createStatement();
             ResultSet rs = s.executeQuery(
                     "SELECT COUNT(*) FROM " + MIGRATION_MARKER_TABLE
                             + " WHERE key = '" + MIGRATION_MARKER_KEY + "'")) {
            if (rs.next()) return rs.getInt(1) > 0;
        } catch (SQLException e) {
            log.debug("Migration marker table not found: {}", e.getMessage());
            return false;
        }
        return false;
    }

    private void writeMarker(Connection cx) throws SQLException {
        try {
            createMarkerTableIfAbsent(cx);
            try (Statement s = cx.createStatement()) {
                s.executeUpdate("INSERT INTO " + MIGRATION_MARKER_TABLE
                        + "(key, value) VALUES ('" + MIGRATION_MARKER_KEY + "', 'done')");
            }
        } catch (SQLException e) {
            log.debug("Marker not written: {}", e.getMessage());
        }
    }

    private void createMarkerTableIfAbsent(Connection cx) throws SQLException {
        try (Statement s = cx.createStatement()) {
            s.execute("CREATE TABLE IF NOT EXISTS " + MIGRATION_MARKER_TABLE
                    + "(key TEXT PRIMARY KEY, value TEXT)");
        }
    }

    /* ---- column / default-value helpers ---- */

    private void ensureColumns(Connection cx) throws Exception {
        for (String col : EXPECTED_COLUMNS) {
            try {
                // Check if column already exists
                boolean exists;
                try (ResultSet rs = cx.getMetaData().getColumns(null, null, "course_runs", col)) {
                    exists = rs.next();
                }

                if (exists) continue;

                // Column is missing -- add it with an appropriate default so SQLite won't reject existing rows.
                String ddl = switch (col) {
                    case "status"           -> "ALTER TABLE course_runs ADD COLUMN status TEXT DEFAULT 'active'";
                    case "semester"         -> "ALTER TABLE course_runs ADD COLUMN semester TEXT";
                    case "study_program"    -> "ALTER TABLE course_runs ADD COLUMN study_program TEXT";
                    case "course_level"     -> "ALTER TABLE course_runs ADD COLUMN course_level TEXT";
                    default                 -> null;
                };

                if (ddl != null) {
                    log.info("Adding column: {}", col);
                    cx.createStatement().executeUpdate(ddl);
                }
            } catch (SQLException e) {
                // Ignore already-exists collisions; other errors are silently swallowed here.
                log.debug("ensureColumn({}) skipped: {}", col, e.getMessage());
            }
        }

        // instructor_id needs special care because Hibernate may have generated it as INTEGER WITHOUT DEFAULT.
        ensureInstructorId(cx);
    }

    /** Insert instructor_id INTEGER column if still absent (some dialects auto-add as BIGINT). */
    private void ensureInstructorId(Connection cx) throws SQLException {
        boolean exists;
        try (ResultSet rs = cx.getMetaData().getColumns(null, null, "course_runs", "instructor_id")) {
            exists = rs.next();
        }

        if (exists) return;

        // SQLite does not support IF NOT EXISTS in ALTER ADD COLUMN, so just execute.
        log.info("Adding column: instructor_id");
        cx.createStatement().executeUpdate("ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER");
    }

    /* ---- status assignment (pure-date-based rule) ---- */

    private void setStatusForExistingRuns(Connection cx) throws SQLException {
        String today = LocalDate.now(ZONE).format(DateTimeFormatter.ISO_DATE);

        // Runs whose end_date is in the past → Completed.
        cx.createStatement().executeUpdate(
                "UPDATE course_runs SET status = 'completed' WHERE end_date < '" + today + "'");

        // Any run that still has no status (null or empty string) → Active as a safety net.
        cx.createStatement().executeUpdate(
                "UPDATE course_runs SET status = 'active' WHERE status IS NULL OR status = ''");
    }
}
