package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * Migration: ensures course_runs has semester, study_program, course_level,
 * assigned_instructor_id, and status columns. Sets status for existing runs:
 *   - Completed if end_date is in the past
 *   - Active otherwise
 * Leaves identity attributes (semester, study_program, course_level, assigned_instructor) unset/null.
 * Idempotent via db_metadata tracking.
 */
@Component
public class CourseRunIdentityMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);

    private static final String MIGRATION_KEY = "courserun_identity_attrs_added";

    private static final String CREATE_META_TABLE = """
            CREATE TABLE IF NOT EXISTS db_metadata (\
                key TEXT PRIMARY KEY,\
                value TEXT\
            )""";

    private final JdbcTemplate jdbcTemplate;

    public CourseRunIdentityMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(ApplicationArguments args) {
        // Ensure metadata table exists
        jdbcTemplate.execute(CREATE_META_TABLE);

        // Check if already migrated (idempotent — safe to run multiple times)
        Integer flag = null;
        try {
            flag = jdbcTemplate.queryForObject(
                    "SELECT value FROM db_metadata WHERE key = ?", Integer.class, MIGRATION_KEY
            );
        } catch (org.springframework.dao.EmptyResultDataAccessException ignored) {
            // No migration state yet — first run
        }
        if (flag != null && flag == 1) {
            log.info("CourseRun identity migration already done. Skipping.");
            return;
        }

        log.info("Running CourseRun identity migration...");

        // Use a single transaction to add all columns (SQLite handles multiple ALTER TABLE in sequence)
        jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN semester TEXT DEFAULT NULL");
        jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN study_program TEXT DEFAULT NULL");
        jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN course_level TEXT DEFAULT NULL");
        jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN assigned_instructor_id INTEGER DEFAULT NULL REFERENCES users(id)");
        
        // Status column with default so existing rows get a value
        String today = LocalDate.now().toString(); // yyyy-MM-dd
        
        // Determine which runs are already ended and need 'COMPLETED', others get 'ACTIVE'
        // First, set default 'ACTIVE' for all
        jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN status TEXT DEFAULT 'ACTIVE'");
        
        // Now update those with end_date before today to COMPLETED
        jdbcTemplate.update("""
                UPDATE course_runs 
                SET status = 'COMPLETED'
                WHERE end_date < ? AND status = 'ACTIVE'
                """, today);

        int completedCount = 0, activeCount = 0;
        
        // Count results for logging
        try {
            Map<String, Object> counts = jdbcTemplate.queryForMap(
                    "SELECT COUNT(CASE WHEN status='COMPLETED' THEN 1 END) as cc, " +
                    "COUNT(CASE WHEN status='ACTIVE' THEN 1 END) as ac " +
                    "FROM course_runs"
            );
            completedCount = ((Number) counts.get("cc")).intValue();
            activeCount = ((Number) counts.get("ac")).intValue();
        } catch (Exception e) {
            log.warn("Could not count migrated runs: {}", e.getMessage());
        }

        // Create index for the foreign key
        jdbcTemplate.execute(
                "CREATE INDEX IF NOT EXISTS idx_course_runs_assigned_instructor ON course_runs(assigned_instructor_id)"
        );
        jdbcTemplate.execute(
                "CREATE INDEX IF NOT EXISTS idx_course_runs_status ON course_runs(status)"
        );

        // Mark migration complete
        jdbcTemplate.update("INSERT OR REPLACE INTO db_metadata (key, value) VALUES (?, 1)", MIGRATION_KEY);

        log.info("CourseRun identity migration complete. Active={}, Completed={}. " +
                "Identity attributes left unset for manual entry.", activeCount, completedCount);
    }
}
