package de.pacer.service;

import jakarta.annotation.PostConstruct;
import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import jakarta.persistence.Query;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

/**
 * Schema migration: adds identity columns to the course_runs table.
 * Uses @PostConstruct with LOWEST_PRECEDENCE so this runs early enough that
 * Hibernate ddl-auto=update finds the columns already present and skips DDL.
 */
@Order(value = Integer.MIN_VALUE)
@Service
public class CourseRunSchemaMigration {

    private static final Logger log = LoggerFactory.getLogger(CourseRunSchemaMigration.class);

    @PersistenceContext
    private EntityManager entityManager;

    @PostConstruct
    public void migrate() {
        try {
            // Check which columns exist
            Query colQuery = entityManager.createNativeQuery(
                    "SELECT name FROM pragma_table_info('course_runs')");
            List<String> existingColumns = colQuery.getResultList();

            boolean changed = false;

            if (!existingColumns.contains("semester")) {
                executeQuietly("ALTER TABLE course_runs ADD COLUMN semester VARCHAR(20)");
                changed = true;
                log.info("CourseRunSchemaMigration: added semester column.");
            }
            if (!existingColumns.contains("study_program")) {
                executeQuietly("ALTER TABLE course_runs ADD COLUMN study_program VARCHAR(20)");
                changed = true;
                log.info("CourseRunSchemaMigration: added study_program column.");
            }
            if (!existingColumns.contains("course_level")) {
                executeQuietly("ALTER TABLE course_runs ADD COLUMN course_level VARCHAR(20)");
                changed = true;
                log.info("CourseRunSchemaMigration: added course_level column.");
            }
            if (!existingColumns.contains("instructor_id")) {
                executeQuietly("ALTER TABLE course_runs ADD COLUMN instructor_id BIGINT");
                changed = true;
                log.info("CourseRunSchemaMigration: added instructor_id column.");
            }
            if (!existingColumns.contains("status")) {
                // SQLite allows NOT NULL with DEFAULT in a single ALTER TABLE
                executeQuietly(
                        "ALTER TABLE course_runs ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'active'");
                changed = true;
                log.info("CourseRunSchemaMigration: added status column.");
            }

            if (changed) {
                // Set completed status for runs whose offering period has ended
                try {
                    Query updateQ = entityManager.createNativeQuery(
                            "UPDATE course_runs SET status = 'completed' " +
                            "WHERE end_date IS NOT NULL AND date(end_date) < date('now')");
                    int updated = updateQ.executeUpdate();
                    log.info("CourseRunSchemaMigration: marked {} run(s) as completed.", updated);
                } catch (Exception e) {
                    log.warn("CourseRunSchemaMigration: could not set completed status — {}", e.getMessage());
                }
            } else {
                log.debug("CourseRunSchemaMigration: all columns already present.");
            }
        } catch (Exception e) {
            log.error("CourseRunSchemaMigration failed!", e);
            throw new RuntimeException("Database migration failed", e);
        }
    }

    private void executeQuietly(String sql) {
        try {
            entityManager.createNativeQuery(sql).executeUpdate();
        } catch (Exception e) {
            log.debug("CourseRunSchemaMigration: {} — {}", sql, e.getMessage());
        }
    }
}
