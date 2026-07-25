package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.annotation.Order;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * Brings every pre-existing course run into the new identity-bearing shape.
 *
 * <p>The four identity attributes (semester, study program, course level,
 * instructor) are deliberately left unset — no value is fabricated or derived —
 * so each pre-existing run surfaces "Needs review" until a person completes it
 * through the edit form. The only thing this migration sets is the {@code status}:
 * <em>Completed</em> if the run's scheduled offering period has already ended
 * (its end date is in the past), otherwise <em>Active</em>. That rule is a pure
 * function of the run's existing dates and is tied to no particular dataset.
 *
 * <p>Runs on normal startup, is safe against a database that already holds runs
 * in the old shape (the normal case), and is idempotent: only rows whose status
 * is still unset are touched, so a second run changes nothing observable. It
 * never alters, re-grades or deletes any result, registration or enrollment.
 */
@Component
@Order(20)
public class CourseRunStatusMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunStatusMigration.class);

    private final JdbcTemplate jdbc;

    public CourseRunStatusMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        if (!hasStatusColumn()) {
            return; // schema without the new column — nothing to backfill
        }

        // A run's offering period has ended when its end date is strictly before
        // today. Dates are stored as YYYY-MM-DD text, so lexical comparison is
        // chronological. Only rows with an unset status are touched (idempotency).
        String today = LocalDate.now().toString();
        int updated = jdbc.update(
                "UPDATE course_runs " +
                "SET status = CASE WHEN end_date < ? THEN 'completed' ELSE 'active' END " +
                "WHERE status IS NULL OR status = ''",
                today);

        if (updated > 0) {
            log.info("Assigned a status to {} pre-existing course run(s).", updated);
        }
    }

    private boolean hasStatusColumn() {
        List<Map<String, Object>> cols = jdbc.queryForList("PRAGMA table_info(course_runs)");
        return cols.stream().anyMatch(c -> "status".equals(String.valueOf(c.get("name"))));
    }
}
