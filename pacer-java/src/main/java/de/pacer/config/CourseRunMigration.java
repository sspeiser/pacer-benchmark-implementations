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
 * Migration that adds identity-bearing fields to course_runs and sets status
 * for existing runs.
 *
 * - Adds columns: semester, study_program, course_level, instructor_id, status
 * - Sets status to 'completed' if the run's end_date has passed, otherwise 'active'
 * - Leaves identity attributes (semester, study_program, course_level, instructor) unset
 *   for existing runs — they will be filled in through the UI later
 * - Idempotent: safe to run multiple times
 */
@Component
public class CourseRunMigration {

    private static final Logger log = LoggerFactory.getLogger(CourseRunMigration.class);
    private static final String TABLE_NAME = "course_runs";

    private final JdbcTemplate jdbc;

    public CourseRunMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @PostConstruct
    public void migrate() {
        try {
            addColumnsIfMissing();
            setInitialStatus();
            log.info("Course run identity migration completed.");
        } catch (Exception e) {
            log.error("Course run migration encountered an error", e);
        }
    }

    private void addColumnsIfMissing() {
        // Add new columns if they don't exist yet
        String[] columns = {"semester", "study_program", "course_level", "instructor_id", "status"};
        String[] types = {
                "TEXT",      // semester - VARCHAR(10) in JPA maps to TEXT in SQLite
                "TEXT",      // study_program
                "TEXT",      // course_level
                "INTEGER",   // instructor_id (FK to users)
                "VARCHAR(10) NOT NULL DEFAULT 'active'"  // status with default
        };

        for (int i = 0; i < columns.length; i++) {
            if (hasColumn(TABLE_NAME, columns[i])) {
                log.debug("Column {} already exists in {}", columns[i], TABLE_NAME);
            } else {
                try {
                    String sql = "ALTER TABLE course_runs ADD COLUMN " + columns[i] + " " + types[i];
                    jdbc.execute(sql);
                    log.info("Added column {} to {}", columns[i], TABLE_NAME);
                } catch (Exception e) {
                    // Column might have been added by another thread/process or DDL race
                    log.debug("Could not add column {}: {}", columns[i], e.getMessage());
                }
            }
        }

        // If status column exists but has NOT NULL constraint issues, handle it:
        // (SQLite ALTER TABLE doesn't support adding NOT NULL without a default in older versions)
        // Set any null values to 'active' after adding the columns
        String fixStatusSql = "UPDATE course_runs SET status = 'active' WHERE status IS NULL";
        int updated = jdbc.update(fixStatusSql);
        if (updated > 0) {
            log.info("Fixed {} rows with null status", updated);
        }
    }

    /**
     * Set initial status for runs that still have the default/unchanged status.
     * If end_date <= today → completed, otherwise → active.
     * Only sets status if it's still the initial placeholder value.
     */
    private void setInitialStatus() {
        String today = LocalDate.now().toString();

        // Find runs where status is still 'active' (default) and update based on dates
        String sql = """
                UPDATE course_runs
                SET status = CASE
                    WHEN end_date <= ? THEN 'completed'
                    ELSE 'active'
                END
                WHERE status = 'active'
                """;

        int updated = jdbc.update(sql, today);
        log.info("Updated status for {} existing runs", updated);
    }

    private boolean hasColumn(String tableName, String columnName) {
        try {
            List<Map<String, Object>> columns = jdbc.queryForList(
                    "SELECT name FROM pragma_table_info(\"" + tableName + "\") WHERE name = \"" + columnName + "\"");
            return !columns.isEmpty();
        } catch (Exception e) {
            log.debug("Could not check for column {} in {}: {}", columnName, tableName, e.getMessage());
            return false;
        }
    }
}
