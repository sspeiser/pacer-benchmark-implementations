package de.pacer.service;

import jakarta.annotation.PostConstruct;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.ResultSet;
import java.time.LocalDate;

/**
 * One-time migration: brings pre-existing course runs into the new shape.
 * - Sets status to 'completed' if end_date has passed, otherwise 'active'.
 * - Leaves identity attributes (semester, study_program, course_level, instructor_id) unset.
 * Idempotent — running a second time changes nothing observable.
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
        setDefaultStatus();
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
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN status TEXT DEFAULT 'active'");
        }
    }

    private void setDefaultStatus() {
        // Set status based on end_date: completed if in the past, active otherwise.
        // Only update rows that still have the default 'active' status — preserves
        // any value already set by a previous run or manual edit.
        String today = LocalDate.now().toString();
        jdbcTemplate.update(
            "UPDATE course_runs SET status = CASE " +
                "WHEN end_date < ? AND status = 'active' THEN 'completed' " +
                "ELSE status END"
            , today
        );
    }
}
