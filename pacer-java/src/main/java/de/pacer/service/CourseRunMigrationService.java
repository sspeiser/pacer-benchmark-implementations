package de.pacer.service;

import jakarta.annotation.PostConstruct;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.ResultSet;
import java.time.LocalDate;

/**
 * Migration service for course run identity attributes.
 * Runs on application startup and is idempotent.
 *
 * - Adds new columns (semester, study_program, course_level, instructor_id, status) if missing.
 * - Sets status to "completed" for runs whose end_date has already passed, "active" otherwise.
 * - Leaves identity attributes unset (null) so they show as "Needs review".
 */
@Service
public class CourseRunMigrationService {

    private final JdbcTemplate jdbcTemplate;

    public CourseRunMigrationService(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @PostConstruct
    void migrate() {
        ensureColumns();
        assignStatuses();
    }

    private boolean columnExists(String table, String column) {
        try (Connection conn = jdbcTemplate.getDataSource().getConnection()) {
            DatabaseMetaData meta = conn.getMetaData();
            try (ResultSet rs = meta.getColumns(conn.getCatalog(), null, table, column)) {
                return rs.next();
            }
        } catch (Exception e) {
            return false;
        }
    }

    private void ensureColumns() {
        if (!columnExists("course_runs", "semester")) {
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN semester TEXT");
        }
        if (!columnExists("course_runs", "study_program")) {
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN study_program TEXT");
        }
        if (!columnExists("course_runs", "course_level")) {
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN course_level TEXT");
        }
        if (!columnExists("course_runs", "instructor_id")) {
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)");
        }
        if (!columnExists("course_runs", "status")) {
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN status TEXT DEFAULT 'active' NOT NULL");
        }
    }

    private void assignStatuses() {
        LocalDate today = LocalDate.now();
        String todayStr = today.toString(); // "yyyy-MM-dd"

        // Set completed for runs whose end_date has already passed and status is not yet meaningful
        jdbcTemplate.update(
            "UPDATE course_runs SET status = 'completed' WHERE end_date < ? AND (status IS NULL OR status = '' OR status = 'active')",
            todayStr
        );

        // Set active for any remaining runs without a status
        jdbcTemplate.update(
            "UPDATE course_runs SET status = 'active' WHERE status IS NULL OR status = ''"
        );
    }
}
