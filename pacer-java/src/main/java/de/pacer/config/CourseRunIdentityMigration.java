package de.pacer.config;

import jakarta.annotation.PostConstruct;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * Migration for course runs to add identity-bearing attributes (semester, study_program,
 * course_level, instructor_id) and status.
 * <p>
 * Sets status based on end_date: 'completed' if end_date has passed, otherwise 'active'.
 * Leaves semester, study_program, course_level, instructor_id unset (NULL).
 * Idempotent: only sets status for runs where it is NULL or empty.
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
        // Check if status column exists (handles first run vs subsequent runs)
        boolean columnExists = jdbcTemplate.queryForObject(
                "SELECT count(*) FROM pragma_table_info('course_runs') WHERE name='status'",
                Integer.class) != null;

        if (!columnExists) {
            log.info("Course run identity migration: status column does not exist yet, skipping.");
            return;
        }

        // Check how many runs have null/empty status
        Integer needsUpdate = jdbcTemplate.queryForObject(
                "SELECT count(*) FROM course_runs WHERE (status IS NULL OR status = '')",
                Integer.class);

        if (needsUpdate == 0) {
            log.info("Course run identity migration: nothing to migrate (all runs have status).");
            return;
        }

        // Set status: completed if end_date < now, otherwise active
        jdbcTemplate.update(
                "UPDATE course_runs SET status = CASE " +
                        "WHEN end_date IS NOT NULL AND end_date < date('now') THEN 'completed' " +
                        "ELSE 'active' END " +
                "WHERE (status IS NULL OR status = '')");

        log.info("Course run identity migration: set initial status for {} run(s).", needsUpdate);
    }
}
