package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;

/**
 * One-time migration: brings pre-existing course runs into the new shape that
 * adds a status (active / completed / demo) plus identity attributes
 * (semester, study program, course level, instructor).
 *
 * Rules:
 * - a run whose scheduled offering period (start_date .. end_date) has already
 *   ended gets status 'completed', every other pre-existing run gets 'active';
 *   a pure function of the run's existing dates, tied to no particular dataset;
 * - the four identity attributes are deliberately left unset — no value is
 *   fabricated or derived; the run shows "Needs review" until a person
 *   completes the attributes through the edit form;
 * - the existing free-text title is left untouched;
 * - no recorded result, registration, enrollment or participant is altered,
 *   re-graded, clamped or deleted.
 *
 * Idempotent: only rows without a status are updated, so a second run
 * changes nothing observable. Runs against an old-shape database (the normal
 * case) as well as a fresh or empty one, identically.
 */
@Component
public class CourseRunStatusMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunStatusMigration.class);

    private final JdbcTemplate jdbcTemplate;

    public CourseRunStatusMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(ApplicationArguments args) {
        List<String> columns = jdbcTemplate.query(
                "PRAGMA table_info(course_runs)", (rs, i) -> rs.getString("name"));

        // Hibernate (ddl-auto=update) already created the columns; these are
        // safety nets so the migration never depends on startup order.
        if (!columns.contains("status")) {
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN status VARCHAR");
        }
        for (String column : new String[] {"semester", "study_program", "course_level", "instructor_id"}) {
            if (!columns.contains(column)) {
                jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN " + column + " "
                        + (column.equals("instructor_id") ? "BIGINT" : "VARCHAR"));
            }
        }

        int updated = jdbcTemplate.update(
                """
                        UPDATE course_runs
                           SET status = CASE
                                 WHEN end_date IS NOT NULL AND date(end_date) < date('now')
                                     THEN 'completed'
                                 ELSE 'active'
                               END
                         WHERE status IS NULL OR status = ''
                        """);

        if (updated > 0) {
            log.info("Course run status migration: assigned a status to {} pre-existing run(s); "
                    + "identity attributes left unset for review", updated);
        }
    }
}
