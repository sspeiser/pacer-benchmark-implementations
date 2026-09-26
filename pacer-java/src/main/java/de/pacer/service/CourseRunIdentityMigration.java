package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import jakarta.annotation.PostConstruct;
import java.util.List;
import java.util.Map;

/**
 * Migration component that backfills the `status` column for pre-existing course_runs.
 * Runs after Hibernate/schema initialization so that ddl-auto=update has already added
 * the new columns (semester, study_program, course_level, instructor_id, status).
 *
 * - Sets status = 'completed' if end_date is in the past, else 'active'.
 * - Leaves the four identity attributes unset (null), so they show as "Needs review".
 * - Idempotent: only affects rows where status IS NULL or empty.
 */
@Component
public class CourseRunIdentityMigration {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @PostConstruct
    public void migrate() {
        try {
            // Check if status column exists (Hibernate ddl-auto=update should have added it)
            List<Map<String, Object>> courseRunsInfo = jdbcTemplate.queryForList(
                    "PRAGMA table_info(course_runs)");
            boolean hasStatusColumn = courseRunsInfo.stream()
                    .anyMatch(row -> "status".equals(((String) row.get("name"))));

            if (!hasStatusColumn) {
                log.warn("course_runs.status column missing. Hibernate ddl-auto=update may not have run yet. Skipping migration.");
                return;
            }

            // Count rows needing migration
            Long countBefore = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM course_runs WHERE status IS NULL OR status = ''", Long.class);

            if (countBefore == null || countBefore == 0) {
                log.info("No pre-existing course_runs need migration. All rows already have a status.");
                return;
            }

            // Backfill status based on end_date vs current date
            jdbcTemplate.update("""
                    UPDATE course_runs
                    SET status = CASE
                        WHEN end_date < date('now') THEN 'completed'
                        ELSE 'active'
                    END
                    WHERE status IS NULL OR status = ''
                    """);

            log.info("Migrated {} pre-existing course_run(s): set status based on end_date, left identity attributes unset.", countBefore);
        } catch (Exception e) {
            log.error("CourseRun identity migration failed: {}", e.getMessage(), e);
            // Don't throw - let the application start even if migration fails
        }
    }
}
