package de.pacer.config;

import jakarta.annotation.PostConstruct;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * Migration that adds identity-bearing attributes to course_runs.
 * <p>
 * Assigns every pre-existing run a status of *Completed* if its scheduled
 * offering period has already ended, otherwise *Active*. Sets no values for
 * the four identity attributes (semester, study_program, course_level, instructor),
 * leaving them as Needs review in the UI.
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
        // Check if migration is needed: status column must exist and have unset values,
        // OR the new columns don't exist yet (handled by Hibernate ddl-auto=update).
        // We check if any rows need status assignment.
        
        Integer needsStatus = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM course_runs WHERE status IS NULL", Integer.class);

        if (needsStatus == null || needsStatus == 0) {
            log.info("Course run identity migration: nothing to migrate (all runs have status).");
            return;
        }

        log.info("Course run identity migration: setting status for {} existing run(s).", needsStatus);

        // Set Completed for ended runs, Active for active/upcoming runs
        int completed = jdbcTemplate.update(
                "UPDATE course_runs SET status = 'completed' WHERE end_date < date('now') AND status IS NULL");
        int active = jdbcTemplate.update(
                "UPDATE course_runs SET status = 'active' WHERE end_date >= date('now') AND status IS NULL");

        log.info("Course run identity migration: complete (completed={}, active={}).", completed, active);
    }
}
