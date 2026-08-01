package de.pacer.service;

import jakarta.persistence.EntityManagerFactory;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;

/**
 * Migration: adds identity attributes to course runs and sets initial status.
 * <p>
 * For every existing run, sets {@code status} to "completed" if its end date has
 * passed or "active" otherwise.  Leaves semester, study program, course level,
 * and instructor unset (NULL) — they are entered through the UI later.
 * <p>
 * Idempotent: runs only when the {@code status} column is present but contains
 * NULL values; running it again changes nothing observable.
 */
@Component
public class CourseRunMigrationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunMigrationRunner.class);

    private final javax.sql.DataSource dataSource;

    public CourseRunMigrationRunner(javax.sql.DataSource dataSource) {
        this.dataSource = dataSource;
    }

    @EventListener(ApplicationReadyEvent.class)
    @Transactional
    public void migrate() {
        if (!hasStatusColumn()) {
            log.info("course_runs.status column not found yet — Hibernate will add it on next startup. Migration skipped.");
            return;
        }

        try (Connection conn = dataSource.getConnection();
             PreparedStatement ps = conn.prepareStatement(
                     "UPDATE course_runs SET status = CASE " +
                     "WHEN end_date < date('now') THEN 'completed' ELSE 'active' END " +
                     "WHERE status IS NULL")) {
            int updated = ps.executeUpdate();
            if (updated > 0) {
                log.info("Migrated {} course run(s) — set initial status based on end date.", updated);
            } else {
                log.info("No course runs need status migration.");
            }
        } catch (SQLException e) {
            log.warn("Course run migration failed: {}", e.getMessage());
        }
    }

    private boolean hasStatusColumn() {
        try (Connection conn = dataSource.getConnection()) {
            DatabaseMetaData meta = conn.getMetaData();
            try (ResultSet columns = meta.getColumns(null, null, "course_runs", null)) {
                while (columns.next()) {
                    if ("status".equals(columns.getString("COLUMN_NAME"))) {
                        return true;
                    }
                }
            }
        } catch (SQLException e) {
            log.warn("Could not check course_runs schema: {}", e.getMessage());
        }
        return false;
    }
}
