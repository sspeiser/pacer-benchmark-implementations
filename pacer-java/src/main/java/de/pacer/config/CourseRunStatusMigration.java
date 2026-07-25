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
 * Historical migration: course runs gained a {@code status} attribute (one of
 * active/completed/demo) together with four identity attributes (semester,
 * study program, course level, instructor).
 *
 * <p>This brings every pre-existing run — created before the attributes existed
 * — into the new shape. A run's status is a pure function of its existing dates:
 * {@code completed} if its scheduled offering period has already ended (end date
 * in the past), otherwise {@code active}. The four identity attributes are left
 * unset (they surface as "Needs review" until a person fills them in through the
 * edit form); the migration fabricates no value for them.
 *
 * <p>It runs on normal application startup, is safe against a database that
 * already holds runs in the old shape (the normal case), and is idempotent: it
 * only fills a status that is still NULL, so a run whose status has already been
 * set (by this migration or by a person) is never touched again.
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

        // Only runs whose status has not yet been set. This makes the migration
        // idempotent and never overrides a status chosen through the UI.
        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT id, end_date FROM course_runs WHERE status IS NULL OR status = ''");

        LocalDate today = LocalDate.now();
        int updated = 0;
        for (Map<String, Object> row : rows) {
            Long id = ((Number) row.get("id")).longValue();
            LocalDate endDate = parseDate(row.get("end_date"));
            boolean ended = endDate != null && endDate.isBefore(today);
            String status = ended ? "completed" : "active";
            jdbc.update("UPDATE course_runs SET status = ? WHERE id = ?", status, id);
            updated++;
        }

        if (updated > 0) {
            log.info("Backfilled status for {} pre-existing course run(s).", updated);
        }
    }

    private LocalDate parseDate(Object raw) {
        if (raw == null) return null;
        String s = String.valueOf(raw).trim();
        if (s.isEmpty()) return null;
        try {
            // Dates are stored as TEXT "YYYY-MM-DD"; tolerate a trailing time part.
            return LocalDate.parse(s.replace(' ', 'T').split("T")[0]);
        } catch (Exception e) {
            log.warn("Could not parse course_run end_date '{}'; treating run as active.", s);
            return null;
        }
    }

    private boolean hasStatusColumn() {
        List<Map<String, Object>> cols = jdbc.queryForList("PRAGMA table_info(course_runs)");
        return cols.stream().anyMatch(c -> "status".equals(String.valueOf(c.get("name"))));
    }
}
