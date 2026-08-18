package de.pacer.config;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * One-time migration: brings pre-existing course runs into the identity-bearing
 * shape by assigning each a status.
 *
 * A run whose scheduled offering period (end_date) has already ended gets
 * "completed", otherwise "active" — a pure function of the run's existing
 * start and end dates, tied to no particular dataset.
 *
 * The four identity attributes (semester, study program, course level,
 * instructor) are deliberately left unset: the migration fabricates no value
 * and derives none from data that does not determine it. Runs stay "Needs
 * review" until a person completes the attributes through the edit form.
 *
 * Idempotent: only rows without a status are updated, and a schema_migrations
 * flag records that it ran. Running it against old-shape data, test fixtures,
 * or an empty database all behave the same, and it never touches results,
 * registrations, enrollments or participants.
 */
@Component
public class CourseRunIdentityMigration implements ApplicationRunner {

    private static final String MIGRATION_NAME = "course_run_identity_v1";

    private final JdbcTemplate jdbcTemplate;

    public CourseRunIdentityMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(ApplicationArguments args) {
        jdbcTemplate.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name varchar(255) not null primary key)");
        Integer alreadyDone = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM schema_migrations WHERE name = ?", Integer.class, MIGRATION_NAME);
        if (alreadyDone != null && alreadyDone > 0) {
            return;
        }

        int updated = jdbcTemplate.update(
                "UPDATE course_runs SET status = " +
                "CASE WHEN end_date < date('now','localtime') THEN 'completed' ELSE 'active' END " +
                "WHERE status IS NULL");

        jdbcTemplate.update("INSERT INTO schema_migrations (name) VALUES (?)", MIGRATION_NAME);
        System.out.println("Course run identity migration complete: " + updated + " run(s) given a status.");
    }
}
