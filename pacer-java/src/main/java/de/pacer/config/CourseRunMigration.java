package de.pacer.config;

import de.pacer.domain.CourseRun;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.JdbcTemplate;

import java.time.LocalDate;
import java.util.List;

@Configuration
public class CourseRunMigration {

    private static final Logger log = LoggerFactory.getLogger(CourseRunMigration.class);

    @Bean
    CommandLineRunner migrateCourseRuns(
            JdbcTemplate jdbcTemplate) {
        return args -> {
            log.info("Starting course run migration...");

            // Check if the new columns exist by trying to query them
            Integer semesterExists = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name='semester'",
                Integer.class);

            boolean needsMigration = (semesterExists == null || semesterExists == 0);

            if (!needsMigration) {
                log.info("Course run migration already completed, skipping.");
                return;
            }

            // Add new columns to course_runs table
            log.info("Adding identity columns to course_runs table...");

            jdbcTemplate.execute(
                "ALTER TABLE course_runs ADD COLUMN semester TEXT");

            jdbcTemplate.execute(
                "ALTER TABLE course_runs ADD COLUMN study_program TEXT");

            jdbcTemplate.execute(
                "ALTER TABLE course_runs ADD COLUMN course_level TEXT");

            jdbcTemplate.execute(
                "ALTER TABLE course_runs ADD COLUMN instructor_id BIGINT");

            // Add index for instructor_id
            try {
                jdbcTemplate.execute(
                    "CREATE INDEX IF NOT EXISTS idx_course_runs_instructor ON course_runs(instructor_id)");
            } catch (Exception e) {
                log.warn("Could not create index on instructor_id: {}", e.getMessage());
            }

            // Add status column with default value
            jdbcTemplate.execute(
                "ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'Active'");

            // Update existing runs with correct status based on end date
            LocalDate today = LocalDate.now();

            List<Long> runIds = jdbcTemplate.queryForList(
                "SELECT id FROM course_runs", Long.class);

            int updatedCount = 0;
            for (Long runId : runIds) {
                String endDateStr = jdbcTemplate.queryForObject(
                    "SELECT end_date FROM course_runs WHERE id = ?",
                    String.class, runId);

                LocalDate endDate = LocalDate.parse(endDateStr);
                String status = endDate.isBefore(today) ? CourseRun.STATUS_COMPLETED : CourseRun.STATUS_ACTIVE;

                jdbcTemplate.update(
                    "UPDATE course_runs SET status = ? WHERE id = ?",
                    status, runId);
                updatedCount++;
            }

            log.info("Course run migration completed. Updated {} runs.", updatedCount);
        };
    }
}
