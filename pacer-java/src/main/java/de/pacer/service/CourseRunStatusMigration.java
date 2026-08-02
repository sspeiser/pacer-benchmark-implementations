package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * Brings pre-existing course runs into the new status shape.
 *
 * <p>Course runs now carry a status (active / completed / demo). Before this
 * change no such column existed, so every existing row is left with a NULL
 * status once Hibernate adds the column. This migration assigns each such run
 * a status that is a pure function of its existing start/end dates: a run whose
 * scheduled offering period has already ended (its end date is strictly in the
 * past) becomes {@code completed}, every other run becomes {@code active}.</p>
 *
 * <p>The four identity attributes — semester, study program, course level and
 * instructor — are deliberately left unset. No value is fabricated and nothing
 * is derived from data that does not determine it; the run simply starts with a
 * "Needs review" indicator until a person completes the attributes through the
 * edit form.</p>
 *
 * <p>The migration is idempotent: it only touches rows whose status is still
 * NULL, so re-running (e.g. on the next application startup) is a no-op. It
 * does not alter, re-grade, clamp or delete any recorded result, registration,
 * enrollment or participant.</p>
 */
@Component
public class CourseRunStatusMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunStatusMigration.class);

    private final JdbcTemplate jdbcTemplate;

    public CourseRunStatusMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        if (!statusColumnExists()) {
            log.info("course_runs has no 'status' column — nothing to migrate.");
            return;
        }

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT id, end_date FROM course_runs WHERE status IS NULL");

        if (rows.isEmpty()) {
            log.info("No course runs without a status — migration is a no-op.");
            return;
        }

        LocalDate today = LocalDate.now();
        int updated = 0;
        for (Map<String, Object> row : rows) {
            long id = ((Number) row.get("id")).longValue();
            String endDateRaw = (String) row.get("end_date");
            String status = "active";
            if (endDateRaw != null && !endDateRaw.isBlank()) {
                try {
                    LocalDate endDate = LocalDate.parse(endDateRaw.trim());
                    if (endDate.isBefore(today)) {
                        status = "completed";
                    }
                } catch (Exception e) {
                    log.warn("Course run {} has unparseable end_date '{}'; defaulting to active.",
                            id, endDateRaw);
                }
            }
            jdbcTemplate.update("UPDATE course_runs SET status = ? WHERE id = ?", status, id);
            updated++;
        }

        log.info("Set status on {} course run(s).", updated);
    }

    private boolean statusColumnExists() {
        List<Map<String, Object>> columns = jdbcTemplate.queryForList("PRAGMA table_info(course_runs)");
        return columns.stream().anyMatch(col -> "status".equals(col.get("name")));
    }
}
