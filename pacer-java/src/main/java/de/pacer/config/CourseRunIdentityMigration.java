package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.time.ZoneId;
import java.util.List;

/**
 * One-time migration that brings pre-existing course runs into the new
 * identity-bearing shape.
 *
 * It assigns every run that has no status yet a status of {@code completed}
 * if its scheduled offering period has already ended, otherwise
 * {@code active} — a pure function of the run's existing start and end dates.
 * The identity attributes (semester, study program, course level, and
 * assigned instructor) are deliberately left unset: the migration fabricates
 * no value, so every pre-existing run starts with a "Needs review"
 * indicator until a person completes the attributes through the edit form.
 * The free-text title is left untouched, and nothing is recorded here about
 * results, registrations, enrollments or participants.
 *
 * Re-running changes nothing observable: only runs whose status is still
 * unset are updated.
 */
@Component
public class CourseRunIdentityMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);

    private final JdbcTemplate jdbcTemplate;

    public CourseRunIdentityMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(ApplicationArguments args) {
        List<String> columns = jdbcTemplate.query(
                "PRAGMA table_info(course_runs)", (rs, i) -> rs.getString("name"));

        // Safety net so the migration does not depend on startup order —
        // Hibernate (ddl-auto=update) normally adds the new columns already.
        for (String column : new String[]{"semester", "study_program", "course_level", "instructor_id", "status"}) {
            if (!columns.contains(column)) {
                jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN " + column + " VARCHAR(255)");
            }
        }

        LocalDate today = LocalDate.now(ZoneId.of("Europe/Berlin"));
        int updated = jdbcTemplate.update(
                "UPDATE course_runs SET status = CASE WHEN end_date < ? THEN 'completed' ELSE 'active' END "
                        + "WHERE status IS NULL",
                today);
        log.info("Course run identity migration: set initial status for {} run(s)", updated);
    }
}
