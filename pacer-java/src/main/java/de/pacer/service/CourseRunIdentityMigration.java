package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.ResultSet;
import java.time.LocalDate;

/**
 * One-time migration: sets the status column on course_runs based on whether the run's end date
 * has passed. Leaves semester, study_program, course_level, and instructor_id as NULL (unset)
 * so pre-existing runs show "Needs review" until an operator fills them in via the edit form.
 * <p>
 * Idempotent — running it a second time changes nothing observable.
 */
@Service
public class CourseRunIdentityMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);

    private final JdbcTemplate jdbcTemplate;

    public CourseRunIdentityMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(String... args) {
        if (!statusColumnExists()) {
            log.info("course_runs.status column does not yet exist — migration skipped (will run next time after schema update).");
            return;
        }

        LocalDate today = LocalDate.now();

        // Set status for runs that don't have one yet.
        // Completed: end_date has passed; Active otherwise.
        int updated = jdbcTemplate.update(
                "UPDATE course_runs SET status = CASE " +
                        "WHEN end_date < date(?) THEN 'completed' " +
                        "ELSE 'active' END " +
                        "WHERE status IS NULL OR status = ''"
                , today.toString()
        );

        log.info("CourseRun identity migration: updated {} runs.", updated);
    }

    private boolean statusColumnExists() {
        try (Connection conn = jdbcTemplate.getDataSource().getConnection()) {
            DatabaseMetaData meta = conn.getMetaData();
            try (ResultSet rs = meta.getColumns(conn.getCatalog(), null, "course_runs", "status")) {
                return rs.next();
            }
        } catch (Exception e) {
            return false;
        }
    }
}
