package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;

/**
 * Migration introducing run status to pre-existing course runs.
 *
 * <p>Course runs previously had no identity attributes and no status. This
 * migration gives every pre-existing run a status: <em>Completed</em> if its
 * scheduled offering period has already ended (a pure function of the run's
 * existing start/end dates), otherwise <em>Active</em>. It sets nothing else:
 * the four identity attributes (semester, study program, course level,
 * instructor) are left unset so every pre-existing run starts with a
 * "Needs review" indicator until a person completes the attributes through the
 * edit form. Existing titles, test dates, registrations, enrollments and
 * results are never touched.
 *
 * <p>Runs automatically on application startup. It works against a database
 * that already holds data in the old shape (the normal case), and is
 * idempotent: a marker row in {@code app_meta} records that the status has
 * been assigned, so it never runs twice against the same database. The
 * {@code status IS NULL} guard makes a second pass a no-op even without the
 * marker.
 */
@Component
public class CourseRunStatusMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunStatusMigration.class);

    private static final String MARKER_KEY = "course_run_status_v1";
    private static final String MARKER_VALUE = "done";

    private final JdbcTemplate jdbcTemplate;

    public CourseRunStatusMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        jdbcTemplate.execute("CREATE TABLE IF NOT EXISTS app_meta (meta_key TEXT PRIMARY KEY, meta_value TEXT)");

        Integer done = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM app_meta WHERE meta_key = ? AND meta_value = ?",
                Integer.class, MARKER_KEY, MARKER_VALUE);
        if (done != null && done > 0) {
            log.info("Course run status migration already applied; skipping.");
            return;
        }

        // Dates are stored as TEXT in YYYY-MM-DD form, so lexicographic comparison
        // is chronological. An offering whose end date has passed is Completed.
        String today = LocalDate.now().toString();
        int completed = jdbcTemplate.update(
                "UPDATE course_runs SET status = 'completed' WHERE status IS NULL AND end_date < ?", today);
        int active = jdbcTemplate.update(
                "UPDATE course_runs SET status = 'active' WHERE status IS NULL AND end_date >= ?", today);

        jdbcTemplate.update("INSERT INTO app_meta (meta_key, meta_value) VALUES (?, ?)", MARKER_KEY, MARKER_VALUE);
        log.info("Course run status migration applied: {} run(s) Completed, {} run(s) Active.", completed, active);
    }
}
