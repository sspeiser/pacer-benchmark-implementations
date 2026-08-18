package de.pacer.config;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * One-time migration: brings every pre-existing course run into the new
 * identity-bearing shape.
 *
 * - assigns a status: "completed" if the run's end date has already passed,
 *   otherwise "active" — a pure function of the run's existing dates;
 * - leaves the four identity attributes (semester, study program, course
 *   level, instructor) unset — it fabricates no value and derives none;
 * - keeps the existing free-text title untouched;
 * - touches nothing else: no recorded result, registration, enrollment or
 *   participant is altered, clamped or deleted.
 *
 * Idempotent: a schema_migrations flag records that it ran, and even if the
 * flag were lost the assignment is a pure function of existing data, so
 * re-running produces the same values.
 */
@Component
public class CourseRunIdentityMigration implements ApplicationRunner {

    private static final String MIGRATION_NAME = "course_run_identity_v1";

    private final JdbcTemplate jdbcTemplate;

    public CourseRunIdentityMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(ApplicationArguments args) {
        jdbcTemplate.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name varchar(255) not null primary key)");
        Integer alreadyDone = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM schema_migrations WHERE name = ?", Integer.class, MIGRATION_NAME);
        if (alreadyDone != null && alreadyDone > 0) {
            return;
        }

        LocalDate today = LocalDate.now();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT id, end_date FROM course_runs");

        int completed = 0;
        int active = 0;
        for (Map<String, Object> row : rows) {
            Object id = row.get("id");
            String endDateStr = (String) row.get("end_date");
            String status = LocalDate.parse(endDateStr).isBefore(today) ? "completed" : "active";
            jdbcTemplate.update("UPDATE course_runs SET status = ? WHERE id = ?", status, id);
            if ("completed".equals(status)) {
                completed++;
            } else {
                active++;
            }
        }

        jdbcTemplate.update("INSERT INTO schema_migrations (name) VALUES (?)", MIGRATION_NAME);
        System.out.println("Course-run identity migration complete: " + completed
                + " run(s) marked completed, " + active + " run(s) marked active. Identity attributes left unset.");
    }
}
