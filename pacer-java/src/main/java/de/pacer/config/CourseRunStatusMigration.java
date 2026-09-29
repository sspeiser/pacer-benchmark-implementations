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
 * One-time, idempotent data migration for the new course-run identity.
 *
 * Brings every pre-existing run into the new shape by assigning a status:
 * *Completed* if the run's scheduled offering period (end date) has already
 * ended, otherwise *Active*. A pure function of the run's existing start and
 * end dates — tied to no particular dataset.
 *
 * The four identity attributes (semester, study program, course level,
 * instructor) are deliberately left unset. No value is fabricated or derived
 * from data that does not determine it — every pre-existing run starts with a
 * "Needs review" indicator until a person completes the attributes through
 * the edit form. The existing free-text title is left untouched.
 *
 * Only rows whose status is still NULL are written, so a second run of the
 * migration changes nothing observable. No recorded result, registration,
 * enrollment or participant is ever altered here.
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
        try {
            List<Map<String, Object>> columns =
                    jdbc.queryForList("PRAGMA table_info(course_runs)");
            boolean hasStatus = columns.stream()
                    .anyMatch(c -> "status".equals(String.valueOf(c.get("name"))));
            if (!hasStatus) {
                return; // nothing to do
            }

            String today = LocalDate.now(ZoneId.of("Europe/Berlin")).toString();
            int completed = jdbc.update(
                    "UPDATE course_runs SET status = 'completed' WHERE status IS NULL AND end_date IS NOT NULL AND end_date < ?",
                    today);
            int active = jdbc.update(
                    "UPDATE course_runs SET status = 'active' WHERE status IS NULL AND (end_date IS NULL OR end_date >= ?)",
                    today);

            if (completed > 0 || active > 0) {
                log.info("Migrated course_runs: {} run(s) -> completed, {} run(s) -> active. "
                        + "Identity attributes left unset (Needs review).", completed, active);
            }
        } catch (Exception e) {
            log.warn("Course-run status migration skipped: {}", e.getMessage());
        }
    }
}
