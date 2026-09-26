package de.pacer.service;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import org.springframework.boot.CommandLineRunner;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * Migration component that adds identity attributes and status to existing course runs.
 * Runs as a CommandLineRunner AFTER Hibernate schema update is complete.
 *
 * - Sets status to 'completed' if end_date has already passed, otherwise 'active'.
 * - Leaves semester, study_program, course_level, instructor_id NULL (Needs review).
 * - Idempotent: running again changes nothing observable.
 */
@Component
public class CourseRunIdentityMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);

    private final JdbcTemplate jdbcTemplate;
    private final CourseRunRepository courseRunRepository;

    public CourseRunIdentityMigration(JdbcTemplate jdbcTemplate,
                                      CourseRunRepository courseRunRepository) {
        this.jdbcTemplate = jdbcTemplate;
        this.courseRunRepository = courseRunRepository;
    }

    @Override
    public void run(String... args) {
        // Check if the 'status' column exists (schema may already have been updated)
        List<Map<String, Object>> tableInfo = jdbcTemplate.queryForList(
                "PRAGMA table_info(course_runs)");
        boolean hasStatusColumn = tableInfo.stream()
                .anyMatch(row -> "status".equals(((String) row.get("name"))));
        boolean hasSemesterColumn = tableInfo.stream()
                .anyMatch(row -> "semester".equals(((String) row.get("name"))));

        if (!hasStatusColumn || !hasSemesterColumn) {
            log.info("Course run identity columns not yet present in schema. Skipping migration.");
            return;
        }

        // Check if there are any runs that still have NULL status (not yet migrated)
        Long nullStatusCount = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM course_runs WHERE status IS NULL", Long.class);

        if (nullStatusCount == null || nullStatusCount == 0) {
            log.info("All course runs already have status. Migration idempotent – nothing to do.");
            return;
        }

        LocalDate today = LocalDate.now();

        // Update status based on end_date
        long updatedActive = jdbcTemplate.update(
                "UPDATE course_runs SET status = 'active' WHERE status IS NULL AND end_date >= ?",
                today.toString());

        long updatedCompleted = jdbcTemplate.update(
                "UPDATE course_runs SET status = 'completed' WHERE status IS NULL AND end_date < ?",
                today.toString());

        log.info("Migrated {} runs to 'active', {} runs to 'completed'. Identity fields left unset.",
                updatedActive, updatedCompleted);
    }
}
