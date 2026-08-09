package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/**
 * Brings pre-existing course runs into the new shape: every run gains a
 * {@code status} of <em>Completed</em> if its scheduled offering period has
 * already ended, otherwise <em>Active</em>. The rule is a pure function of the
 * run's existing start/end dates and is tied to no particular dataset.
 *
 * <p>The four identity attributes — semester, study program, course level and
 * instructor — are left unset (they start as <em>Needs review</em> and are
 * completed by a person through the edit form). The free-text title is never
 * touched, and no recorded result, registration, enrollment or participant is
 * altered, re-graded, clamped or deleted.
 *
 * <p>Runs automatically on application startup (the {@code status} column is
 * created by {@code ddl-auto=update} before this runs). It is idempotent: only
 * runs whose status is still unset are updated, so applying it a second time
 * changes nothing observable.
 */
@Component
public class CourseRunStatusMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunStatusMigration.class);

    private final JdbcTemplate jdbcTemplate;

    public CourseRunStatusMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        int updated = jdbcTemplate.update(
                "UPDATE course_runs SET status = CASE "
                        + "WHEN end_date < date('now') THEN 'completed' ELSE 'active' END "
                        + "WHERE status IS NULL OR status = ''");
        if (updated > 0) {
            log.info("Course run status migration applied: assigned a status to {} pre-existing run(s).", updated);
        }
    }
}
