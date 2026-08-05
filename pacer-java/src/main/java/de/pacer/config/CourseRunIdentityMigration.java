package de.pacer.config;

import jakarta.annotation.PostConstruct;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * Migration: course-run identity attributes.
 * <p>
 * Adds the status column (and identity columns) to pre-existing course runs.
 * Sets status = 'completed' for runs whose end_date has already passed,
 * otherwise 'active'. Leaves semester, study_program, course_level and
 * assigned_instructor unset (NULL) — they show as "Needs review" in the UI.
 * <p>
 * Idempotent: safe to run multiple times; no-op against an already-migrated database.
 */
@Component
public class CourseRunIdentityMigration {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);

    private final JdbcTemplate jdbcTemplate;

    public CourseRunIdentityMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @PostConstruct
    void migrate() {
        // First add all columns (idempotent — existing columns cause harmless errors)
        tryAddColumn("semester", "TEXT NULL");
        tryAddColumn("study_program", "TEXT NULL");
        tryAddColumn("course_level", "TEXT NULL");
        tryAddColumn("assigned_instructor", "TEXT NULL");

        // Check if status column already exists by trying to query it
        boolean hasStatusColumn = columnExists("status");

        if (!hasStatusColumn) {
            // Add status column with a default of 'active' so existing rows get a value
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'");
            log.info("Course run identity migration: added status column.");
        }

        // Check if migration was already applied (status has values)
        Long totalCount = jdbcTemplate.queryForObject(
                "SELECT count(*) FROM course_runs", Long.class);
        Integer nullStatusCount = jdbcTemplate.queryForObject(
                "SELECT count(*) FROM course_runs WHERE status IS NULL", Integer.class);

        if (totalCount != null && (nullStatusCount == null || nullStatusCount == 0)) {
            // All rows already have status values — assume migrated
            log.info("Course run identity migration: nothing to do (status already populated).");
            return;
        }

        // Set status based on end_date: completed if end_date has passed, active otherwise
        int rowsAffected = jdbcTemplate.update(
                "UPDATE course_runs SET status = 'completed' WHERE end_date < date('now') AND status != 'completed'");
        log.info("Course run identity migration: set status for {} existing run(s).", rowsAffected);

        log.info("Course run identity migration: complete.");
    }

    private boolean columnExists(String columnName) {
        try {
            jdbcTemplate.queryForObject(
                    "SELECT \"" + columnName + "\" FROM course_runs LIMIT 0", String.class);
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    private void tryAddColumn(String column, String type) {
        try {
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN \"" + column + "\" " + type);
            log.info("Added column '{}' to course_runs.", column);
        } catch (Exception e) {
            // Column likely already exists — ignore
            if (!e.getMessage().contains("duplicate column name")
                    && !e.getMessage().contains("already exists")) {
                log.warn("Issue adding column '{}': {}", column, e.getMessage());
            }
        }
    }
}
