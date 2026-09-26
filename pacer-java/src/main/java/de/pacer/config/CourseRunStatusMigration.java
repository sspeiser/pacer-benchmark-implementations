package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.util.List;

/**
 * Brings pre-existing course runs (created before runs carried a status)
 * into the new shape:
 *
 * <ul>
 *   <li>Status is derived purely from the run's existing dates: a run whose
 *       ending date is in the past is <em>Completed</em>, otherwise
 *       <em>Active</em>.</li>
 *   <li>The four identity attributes (semester, study program, course level,
 *       instructor) are deliberately left unset — nothing fabricates or
 *       derives a value; such runs surface as "Needs review" in the UI until
 *       a person completes them through the edit form.</li>
 *   <li>The existing free-text title is untouched; no recorded result,
 *       registration, enrollment or participant is modified.</li>
 * </ul>
 *
 * Idempotent: rows that already carry a status are never rewritten, so a
 * second run (against the same or a production-shaped database) changes
 * nothing observable.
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

        // Hibernate (ddl-auto=update) normally creates these columns; the guards
        // below make the migration independent of startup order.
        if (!columns.contains("semester")) {
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN semester VARCHAR(255)");
        }
        if (!columns.contains("study_program")) {
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN study_program VARCHAR(255)");
        }
        if (!columns.contains("course_level")) {
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN course_level VARCHAR(255)");
        }
        if (!columns.contains("instructor_id")) {
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN instructor_id BIGINT");
        }
        if (!columns.contains("status")) {
            jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN status VARCHAR(255)");
        }

        // Derive status for runs that have none: ended -> completed, else active.
        int completed = jdbcTemplate.update(
                "UPDATE course_runs SET status = 'completed' WHERE status IS NULL AND end_date IS NOT NULL AND end_date < ?",
                LocalDate.now().toString());
        int active = jdbcTemplate.update(
                "UPDATE course_runs SET status = 'active' WHERE status IS NULL");

        if (completed + active > 0) {
            log.info("Course-run status migration: set {} run(s) to completed, {} run(s) to active",
                    completed, active);
        }
    }
}
