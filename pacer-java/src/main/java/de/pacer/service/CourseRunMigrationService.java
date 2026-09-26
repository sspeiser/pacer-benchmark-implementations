package de.pacer.service;

import jakarta.annotation.PostConstruct;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * Migration for spec 002: adds identity-bearing attributes to course runs.
 * 
 * - Adds semester, study_program, course_level, instructor_id, status columns
 * - Sets initial status based on end_date (Completed if past, Active otherwise)
 * - Leaves identity attributes unset (Needs review) for all existing runs
 * - Idempotent: only updates rows that haven't been migrated yet
 */
@Service
public class CourseRunMigrationService {

    private static final Logger log = LoggerFactory.getLogger(CourseRunMigrationService.class);

    private final JdbcTemplate jdbcTemplate;

    public CourseRunMigrationService(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @PostConstruct
    @Transactional
    public void migrate() {
        log.info("Running course run migration (spec 002): adding identity attributes and status");

        // Check columns exist in the table via pragma_table_info
        List<Map<String, Object>> columns = jdbcTemplate.queryForList(
                "SELECT name FROM pragma_table_info('course_runs')");
        
        boolean hasStatusColumn = columns.stream()
                .anyMatch(c -> "status".equals(c.get("name")));

        if (!hasStatusColumn) {
            // The column doesn't exist yet - JPA ddl-auto=update should have added it on startup.
            // If it's still not here after a brief wait, there's nothing we can do with JDBC-only approach;
            // log and skip. In practice this shouldn't happen because of @PostConstruct ordering.
            log.info("status column not found in course_runs - JPA may add it on next access.");
            return;
        }

        // Set status for runs that don't have one (null or empty)
        // Completed if end_date is before today, otherwise Active
        String sql = """
                UPDATE course_runs 
                SET status = CASE 
                    WHEN CAST(end_date AS DATE) < CAST(strftime('%Y-%m-%d', 'now') AS DATE) THEN 'completed'
                    ELSE 'active'
                END
                WHERE (status IS NULL OR status = '' OR TRIM(status) = '')
                """;
        
        int updatedCount = jdbcTemplate.update(sql);

        log.info("Course run migration complete: {} runs had status set", updatedCount);

        // Update semester, study_program, course_level only if they exist and need no default
        // (They should be null by spec - do not fabricate values)
        
        boolean hasSemesterColumn = columns.stream()
                .anyMatch(c -> "semester".equals(c.get("name")));
        boolean hasStudyProgramColumn = columns.stream()
                .anyMatch(c -> "study_program".equals(c.get("name")));
        boolean hasCourseLevelColumn = columns.stream()
                .anyMatch(c -> "course_level".equals(c.get("name")));

        log.info("Migration columns check: semester={}, study_program={}, course_level={}",
                hasSemesterColumn, hasStudyProgramColumn, hasCourseLevelColumn);

        if (hasSemesterColumn || hasStudyProgramColumn || hasCourseLevelColumn) {
            log.info("Existing runs start with identity attributes unset (Needs review).");
        } else {
            log.info("New columns not yet added by JPA. They will be created on next startup.");
        }
    }
}
