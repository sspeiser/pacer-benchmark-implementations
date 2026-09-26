package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import jakarta.annotation.PostConstruct;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * Migration for spec 002: adds identity-bearing attributes to course runs.
 * 
 * Adds columns: semester, study_program, course_level, instructor_id, status.
 * Sets status to 'completed' if end_date has passed, 'active' otherwise.
 * Leaves semester, study_program, course_level, and instructor unset.
 * Does not alter any recorded results, registrations, enrollments or participants.
 */
@Component
public class CourseRunIdentityMigration {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);

    private final JdbcTemplate jdbc;

    public CourseRunIdentityMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @PostConstruct
    @Transactional
    public void migrate() {
        try {
            // SQLite limitation: can't add NOT NULL column without default.
            // So we add columns nullable, set values for existing rows, then done.
            
            ensureColumn("course_runs", "semester", "'TEXT'");
            ensureColumn("course_runs", "study_program", "'TEXT'");
            ensureColumn("course_runs", "course_level", "'TEXT'");
            
            if (!hasColumn("course_runs", "instructor_id")) {
                jdbc.execute("ALTER TABLE course_runs ADD COLUMN \"instructor_id\" INTEGER");
                log.info("Added column: course_runs.instructor_id");
            }

            // For status column - add as varchar(20) with default 'active' to satisfy SQLite NOT NULL requirement
            if (!hasColumn("course_runs", "status")) {
                jdbc.execute("ALTER TABLE course_runs ADD COLUMN \"status\" VARCHAR(20) DEFAULT 'active'");
                log.info("Added column: course_runs.status (with default 'active')");
            }

            // Set status for existing runs based on whether end_date has passed
            setExistingRunStatuses();

            log.info("Course run identity migration completed.");
        } catch (Exception e) {
            log.error("Course run identity migration encountered an error", e);
        }
    }

    private void ensureColumn(String table, String column, String typeSpec) {
        if (!hasColumn(table, column)) {
            String sql = "ALTER TABLE " + table + " ADD COLUMN \"" + column + "\" " + typeSpec;
            jdbc.execute(sql);
            log.info("Added column: {}.{}", table, column);
        }
    }

    private void setExistingRunStatuses() {
        LocalDate today = LocalDate.now();
        
        // Set status for all runs - handles both existing 'active' values and NULL values
        // Past end_date → completed, future end_date → active
        String updateSql = """
                UPDATE course_runs 
                SET status = CASE 
                    WHEN end_date < ? THEN 'completed' 
                    ELSE 'active' 
                END
                WHERE LOWER(status) NOT IN ('active', 'completed', 'demo') OR status IS NULL
                """;
        int updated = jdbc.update(updateSql, today.toString());
        
        if (updated > 0) {
            log.info("Updated status for {} run(s).", updated);
        } else {
            log.info("All runs already have valid status. Skipping.");
        }
    }

    private boolean hasColumn(String tableName, String columnName) {
        try {
            List<Map<String, Object>> columns = jdbc.queryForList(
                "SELECT \"name\" FROM pragma_table_info(\"" + tableName + "\") WHERE \"name\" = \"" + columnName + "\"");
            return !columns.isEmpty();
        } catch (Exception e) {
            log.debug("Could not check for column {} in table {}, assuming no", columnName, tableName);
            return false;
        }
    }
}
