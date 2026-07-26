package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * Brings pre-existing course runs into the new identity-bearing shape.
 *
 * Every run created before runs carried a status has a NULL status column (added
 * by Hibernate's schema update). This assigns each such run a status of
 * "completed" if its scheduled offering period has already ended, otherwise
 * "active" — a pure function of the run's existing start/end dates. It fabricates
 * no identity attributes (semester, study program, course level, instructor stay
 * unset, so the run shows "Needs review" until a person completes it).
 *
 * Idempotent: it only touches rows whose status is still unset, so a second run
 * changes nothing. It never alters any result, registration, enrollment or
 * participant.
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
        if (!hasStatusColumn()) {
            return;  // a database that never had course_runs
        }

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
            log.info("Assigned a status to {} pre-existing course run(s).", updated);
        }
    }

    private LocalDate parseDate(Object raw) {
        if (raw == null) return null;
        String s = raw.toString().trim();
        if (s.isEmpty()) return null;
        try {
            return LocalDate.parse(s.replace(' ', 'T').split("T")[0]);
        } catch (Exception e) {
            return null;
        }
    }

    private boolean hasStatusColumn() {
        List<Map<String, Object>> columns = jdbc.queryForList("PRAGMA table_info(course_runs)");
        return columns.stream().anyMatch(c -> "status".equals(c.get("name")));
    }
}
