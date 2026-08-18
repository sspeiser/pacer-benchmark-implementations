package de.pacer.config;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.time.ZoneId;
import java.util.List;
import java.util.Map;

/**
 * One-time migration bringing pre-existing course runs into the new
 * identity-bearing shape: every run that has no status yet gets one derived
 * purely from its existing dates — *Completed* if its scheduled offering
 * period has already ended, otherwise *Active*.
 *
 * The four identity attributes (semester, study program, course level,
 * instructor) are deliberately left unset: no value is fabricated or derived
 * from data that does not determine it. Those runs therefore start as
 * "Needs review" and are completed by a person through the edit form.
 *
 * The migration touches no other data (results, registrations, enrollments
 * or participants) and keeps the existing free-text title untouched.
 * Idempotent: a schema_migrations flag records that it ran, and the update
 * only affects rows whose status is still NULL.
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

        LocalDate today = LocalDate.now(ZoneId.of("Europe/Berlin"));
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT id, end_date FROM course_runs WHERE status IS NULL");

        int updated = 0;
        for (Map<String, Object> row : rows) {
            Object end = row.get("end_date");
            LocalDate endDate = parseDate(end);
            // Pure function of the existing dates: offering period already ended -> Completed.
            String status = (endDate != null && endDate.isBefore(today)) ? "completed" : "active";
            jdbcTemplate.update("UPDATE course_runs SET status = ? WHERE id = ?", status, row.get("id"));
            updated++;
        }

        jdbcTemplate.update("INSERT INTO schema_migrations (name) VALUES (?)", MIGRATION_NAME);
        System.out.println("Course-run identity migration complete: " + updated + " run(s) assigned a status.");
    }

    private LocalDate parseDate(Object value) {
        if (value instanceof LocalDate date) {
            return date;
        }
        if (value == null) {
            return null;
        }
        try {
            return LocalDate.parse(value.toString().trim());
        } catch (RuntimeException e) {
            return null;
        }
    }
}
