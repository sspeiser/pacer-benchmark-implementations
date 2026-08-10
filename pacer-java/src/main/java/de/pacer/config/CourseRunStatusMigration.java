package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.InitializingBean;
import org.springframework.context.annotation.DependsOn;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.time.ZoneId;

/**
 * Brings pre-existing course runs into the identity-bearing shape: every run
 * whose status is still unset gets "completed" if its offering period has
 * already ended, otherwise "active" — a pure function of the run's existing
 * start and end dates.
 *
 * The four identity attributes (semester, study program, course level,
 * instructor) are deliberately left unset: the migration fabricates no value.
 * They surface as "Needs review" until a person completes them via the edit
 * form. Titles and all recorded results, registrations and enrollments are
 * untouched.
 *
 * Idempotent: only rows without a status are touched. Depends on the
 * EntityManagerFactory so Hibernate's schema update has already added the new
 * columns, and runs before the web server accepts requests.
 */
@Component
@DependsOn("entityManagerFactory")
public class CourseRunStatusMigration implements InitializingBean {

    private static final Logger log = LoggerFactory.getLogger(CourseRunStatusMigration.class);

    private final JdbcTemplate jdbc;

    public CourseRunStatusMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void afterPropertiesSet() {
        // Dates are stored as ISO "YYYY-MM-DD" text, so string comparison is
        // chronological. Week anchoring uses Europe/Berlin throughout the app.
        String today = LocalDate.now(ZoneId.of("Europe/Berlin")).toString();
        int updated = jdbc.update("""
                UPDATE course_runs
                SET status = CASE WHEN end_date < ? THEN 'completed' ELSE 'active' END
                WHERE status IS NULL OR status = ''""", today);
        if (updated > 0) {
            log.info("Assigned a status to {} pre-existing course run(s).", updated);
        }
    }
}
