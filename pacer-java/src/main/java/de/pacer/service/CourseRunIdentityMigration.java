package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * Migration: adds identity columns (semester, study_program, course_level, instructor_id)
 * and status to the course_runs table. Pre-existing runs get status based on end date
 * (Completed if past, Active otherwise). Identity attributes remain unset.
 *
 * Idempotent – marked by a migration flag row.
 */
@Component
public class CourseRunIdentityMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);
    private static final String MIGRATION_KEY = "courserun_identity_added";

    private final JdbcTemplate jdbcTemplate;

    public CourseRunIdentityMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(String... args) {
        ensureFlagTable();
        if (isMigrated()) {
            log.info("Course-run identity migration already applied – skipping.");
            return;
        }

        migrate();
        markMigrated();
        log.info("Course-run identity migration complete.");
    }

    private void ensureFlagTable() {
        jdbcTemplate.execute(
                "CREATE TABLE IF NOT EXISTS _migration_flags (key TEXT PRIMARY KEY, value TEXT)");
    }

    private boolean isMigrated() {
        Integer count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM _migration_flags WHERE key='" + MIGRATION_KEY + "'",
                Integer.class);
        return count != null && count > 0;
    }

    private void markMigrated() {
        jdbcTemplate.update(
                "INSERT OR IGNORE INTO _migration_flags (key, value) VALUES (?, 'done')",
                MIGRATION_KEY);
    }

    private void migrate() {
        log.info("Starting course-run identity migration …");
        LocalDate now = LocalDate.now();

        // Add identity columns if they don't exist
        addColumnIfExists("course_runs", "semester", "TEXT");
        addColumnIfExists("course_runs", "study_program", "TEXT");
        addColumnIfExists("course_runs", "course_level", "TEXT");
        addColumnIfExists("course_runs", "instructor_id", "INTEGER");

        // Add status column – use a default so SQLite accepts NOT NULL for existing rows
        addColumnIfExists("course_runs", "status", "VARCHAR(20) DEFAULT 'ACTIVE'");

        // Set status based on end_date for existing rows that still have default value
        setRunStatus(now);

        log.info("Migration finished.");
    }

    /**
     * Adds a column to the table if it doesn't already exist.
     * Uses PRAGMA table_info to check for existence first (idempotent).
     */
    private void addColumnIfExists(String table, String column, String definition) {
        List<Map<String, Object>> columns = jdbcTemplate.queryForList(
                "PRAGMA table_info(" + table + ")");

        boolean exists = columns.stream()
                .anyMatch(col -> column.equalsIgnoreCase((String) col.get("name")));

        if (exists) {
            log.info("  Column {} already exists in {} – skipping.", column, table);
            return;
        }

        jdbcTemplate.execute(
                "ALTER TABLE " + table + " ADD COLUMN " + column + " " + definition);
        log.info("  Added column {} to {}", column, table);
    }

    /**
     * Sets status for all existing runs: Completed if end_date < today, Active otherwise.
     */
    private void setRunStatus(LocalDate now) {
        // Update runs that have ended (NULL or default ACTIVE status)
        jdbcTemplate.update(
                "UPDATE course_runs SET status = 'COMPLETED' WHERE end_date < ? AND (status IS NULL OR status = 'ACTIVE')",
                now.toString());

        // Ensure all remaining runs get ACTIVE if still null
        jdbcTemplate.update(
                "UPDATE course_runs SET status = 'ACTIVE' WHERE status IS NULL");

        log.info("  Status values set for existing runs.");
    }
}
