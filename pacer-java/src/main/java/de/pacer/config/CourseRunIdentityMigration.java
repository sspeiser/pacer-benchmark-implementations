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
 * Brings pre-existing course runs into the identity-bearing shape introduced by
 * this change. A run gains a {@code status}: it is <em>Completed</em> if its
 * scheduled offering period has already ended (its end date is in the past),
 * otherwise <em>Active</em>. This is a pure function of the run's existing
 * start/end dates and is tied to no particular dataset.
 *
 * <p>The four identity attributes (semester, study program, course level,
 * instructor) are intentionally left unset: the migration fabricates no value
 * and derives none. Every pre-existing run therefore surfaces as
 * <em>Needs review</em> until a person completes it through the edit form.
 *
 * <p>It is idempotent — only rows whose {@code status} is still null are
 * touched, so a second run changes nothing observable — and it never alters any
 * recorded result, registration, enrollment or participant. It runs identically
 * against production data, test fixtures, or an empty database.
 */
@Component
@Order(20)
public class CourseRunIdentityMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);

    private final JdbcTemplate jdbc;

    public CourseRunIdentityMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        if (!hasStatusColumn()) {
            return; // schema without the new column — nothing to migrate
        }

        // Only rows that have not yet been assigned a status. This is what makes
        // the migration idempotent: re-running never re-touches a migrated row.
        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT id, end_date FROM course_runs WHERE status IS NULL OR status = ''");

        LocalDate today = LocalDate.now();
        int updated = 0;
        for (Map<String, Object> row : rows) {
            Long id = ((Number) row.get("id")).longValue();
            LocalDate endDate = parseDate(String.valueOf(row.get("end_date")));
            // Offering period already ended -> Completed, otherwise Active.
            boolean ended = endDate != null && endDate.isBefore(today);
            String status = ended ? "completed" : "active";
            jdbc.update("UPDATE course_runs SET status = ? WHERE id = ?", status, id);
            updated++;
        }

        if (updated > 0) {
            log.info("Assigned a status to {} pre-existing course run(s).", updated);
        }
    }

    private static LocalDate parseDate(String raw) {
        if (raw == null || raw.isBlank() || "null".equals(raw)) {
            return null;
        }
        String s = raw.trim();
        try {
            return LocalDate.parse(s);
        } catch (Exception ignore) {
            // fall through: value may carry a time component
        }
        try {
            return LocalDate.parse(s.replace(' ', 'T').split("T")[0]);
        } catch (Exception ignore) {
            return null;
        }
    }

    private boolean hasStatusColumn() {
        List<Map<String, Object>> cols = jdbc.queryForList("PRAGMA table_info(course_runs)");
        return cols.stream().anyMatch(c -> "status".equals(String.valueOf(c.get("name"))));
    }
}
