package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import jakarta.annotation.PostConstruct;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * One-time migration that adds identity-bearing columns to course_runs and sets
 * the status based on existing start/end dates. Pre-existing runs get:
 * - status = "completed" if end_date has passed, "active" otherwise
 * - semester, study_program, course_level, instructor_id left as NULL (Needs review)
 * 
 * Idempotent — safe to run multiple times. Does not alter existing results,
 * registrations, enrollments or participants.
 */
@Component
public class CourseRunIdentityMigration {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);

    private final JdbcTemplate jdbc;

    public CourseRunIdentityMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @PostConstruct
    public void migrate() {
        try {
            // Step 1: Add columns if they don't exist (idempotent SQL via IF NOT EXISTS in ALTER)
            ensureColumn("course_runs", "semester", "TEXT");
            ensureColumn("course_runs", "study_program", "TEXT");
            ensureColumn("course_runs", "course_level", "TEXT");
            ensureColumn("course_runs", "instructor_id", "INTEGER REFERENCES users(id)");
            ensureColumn("course_runs", "status", "TEXT NOT NULL DEFAULT 'active'");

            // Step 2: Set status for rows that still have the default or need recalculation.
            // A run is "completed" if its end_date has already passed (before today).
            // Otherwise it's "active". Only set status if not yet explicitly set differently
            // from our migration markers, or if column was just added.
            LocalDate now = LocalDate.now();
            
            // Check if any rows need status calculation (all rows, since we set based on dates)
            String checkSql = """
                SELECT COUNT(*) FROM course_runs 
                WHERE status IS NULL OR TRIM(COALESCE(status, '')) = ''
                """;
            
            boolean hasUnsetStatus = false;
            try {
                Integer unsetCount = jdbc.queryForObject(checkSql, Integer.class);
                hasUnsetStatus = (unsetCount != null && unsetCount > 0);
            } catch (Exception e) {
                // Column might not exist yet or other issue - proceed to update anyway
                log.debug("Could not check status migration state", e);
                hasUnsetStatus = true;
            }

            if (!hasUnsetStatus) {
                log.info("No course runs need status assignment. Migration skipped.");
                return;
            }

            // Set all runs to the appropriate status based on end_date
            String updateCompletedSql = """
                UPDATE course_runs 
                SET status = 'completed' 
                WHERE (status IS NULL OR TRIM(COALESCE(status, '')) = '') 
                  AND end_date < ?
                """;
            int completedCount = jdbc.update(updateCompletedSql, now.atStartOfDay());
            
            String updateActiveSql = """
                UPDATE course_runs 
                SET status = 'active' 
                WHERE (status IS NULL OR TRIM(COALESCE(status, '')) = '') 
                  AND end_date >= ?
                """;
            int activeCount = jdbc.update(updateActiveSql, now.atStartOfDay());

            log.info("Course run identity migration completed: {} runs set to completed, {} set to active.",
                    completedCount, activeCount);

        } catch (Exception e) {
            log.error("Course run identity migration encountered an error", e);
        }
    }

    private void ensureColumn(String tableName, String columnName, String columnDefinition) {
        try {
            if (!hasColumn(tableName, columnName)) {
                String sql = "ALTER TABLE " + tableName + " ADD COLUMN \"" + columnName + "\" " + columnDefinition;
                jdbc.execute(sql);
                log.info("Added column {} to table {}", columnName, tableName);
            }
        } catch (Exception e) {
            // Column might exist or other issue - continue
            log.debug("Could not add column {} to {}: {}", columnName, tableName, e.getMessage());
        }
    }

    private boolean hasColumn(String tableName, String columnName) {
        try {
            List<Map<String, Object>> columns = jdbc.queryForList(
                "SELECT name FROM pragma_table_info(\"" + tableName + "\") WHERE name = \"" + columnName + "\"");
            return !columns.isEmpty();
        } catch (Exception e) {
            log.debug("Could not check for column {} in {}", columnName, tableName);
            return false;
        }
    }
}
