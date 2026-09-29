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
import java.util.Map;

/**
 * One-time, idempotent data migration for the new course-run identity
 * attributes (semester, study program, course level, instructor, status).
 *
 * The four identity attributes are deliberately left unset — the migration
 * fabricates no value — so every pre-existing run shows a "Needs review"
 * indicator until a person completes them through the edit form. The title is
 * kept untouched.
 *
 * The status is derived from the run's existing dates alone: a run whose
 * scheduled offering period has already ended becomes "completed", otherwise
 * "active". The update is scoped to rows that have no status yet, so running
 * the migration again (or restarting the app) changes nothing observable and
 * never clobbers a status that was later set through the UI.
 *
 * No recorded result, registration, enrollment or participant is touched.
 */
@Component
public class CourseRunIdentityMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);

    private final JdbcTemplate jdbc;

    public CourseRunIdentityMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        List<Map<String, Object>> columns = jdbc.queryForList("PRAGMA table_info(course_runs)");
        boolean hasStatus = columns.stream().anyMatch(c -> "status".equals(c.get("name")));
        if (!hasStatus) {
            return; // unexpected shape; nothing to do
        }

        // Dates are stored as YYYY-MM-DD strings, so lexicographic comparison
        // is chronological comparison.
        String today = LocalDate.now(ZoneId.of("Europe/Berlin")).toString();
        int updated = jdbc.update(
                "UPDATE course_runs SET status = CASE " +
                "  WHEN end_date < ? THEN 'completed' ELSE 'active' END " +
                "WHERE status IS NULL", today);
        if (updated > 0) {
            log.info("Migrated {} course run(s) to the new identity shape (status from end date).", updated);
        }
    }
}
