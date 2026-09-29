package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time, idempotent migration that brings pre-existing course runs into the
 * identity-bearing shape added by the course-run spec.
 *
 * It assigns every run without a status a status derived purely from the run's
 * existing dates: *Completed* if its offering period has already ended
 * (end date before today), otherwise *Active*. It fabricates no values for
 * the four identity attributes (semester, study program, course level,
 * instructor) — those intentionally start unset ("Needs review") and are
 * entered through the edit form by a person. It touches no other data.
 *
 * Idempotent: runs whose status is already set are never modified, so a
 * second run changes nothing observable.
 */
@Component
public class CourseRunStatusMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunStatusMigration.class);

    private final JdbcTemplate jdbc;

    public CourseRunStatusMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        List<Map<String, Object>> columns =
                jdbc.queryForList("PRAGMA table_info(course_runs)");
        boolean hasStatus = columns.stream()
                .anyMatch(c -> "status".equals(c.get("name")));
        if (!hasStatus) {
            // Normally created by Hibernate (ddl-auto=update); ensure it exists either way.
            jdbc.execute("ALTER TABLE course_runs ADD COLUMN status varchar(255)");
        }

        int completed = jdbc.update(
                "UPDATE course_runs SET status = 'completed' " +
                "WHERE (status IS NULL OR status = '') AND end_date IS NOT NULL AND date(end_date) < date('now')");
        int active = jdbc.update(
                "UPDATE course_runs SET status = 'active' " +
                "WHERE (status IS NULL OR status = '') AND (end_date IS NULL OR date(end_date) >= date('now'))");

        if (completed + active > 0) {
            log.info("Migrated course_runs: assigned status to {} pre-existing run(s) " +
                            "({} completed, {} active); identity attributes left unset (Needs review).",
                    completed + active, completed, active);
        }
    }
}
