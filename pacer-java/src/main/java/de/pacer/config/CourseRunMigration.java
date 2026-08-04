package de.pacer.config;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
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
            JdbcTemplate jdbcTemplate,
            CourseRunRepository courseRunRepository) {
        return args -> {
            log.info("Starting course run migration...");

            // Check if status column exists, add it if needed
            Integer statusColumnExists = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name='status'",
                    Integer.class);

            boolean needsStatusAdd = (statusColumnExists == null || statusColumnExists == 0);
            if (needsStatusAdd) {
                log.info("Adding 'status' column to course_runs table...");
                jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN status VARCHAR(255)");
            }

            // Check for other columns and add them if needed
            Integer semesterColumnExists = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name='semester'",
                    Integer.class);

            if (semesterColumnExists == null || semesterColumnExists == 0) {
                log.info("Adding 'semester', 'study_program', 'course_level', 'instructor_id' columns...");
                jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN semester VARCHAR(255)");
                jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN study_program VARCHAR(255)");
                jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN course_level VARCHAR(255)");
                jdbcTemplate.execute("ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER");
            }

            // Get all course runs and update status based on dates for existing runs
            List<CourseRun> runs = courseRunRepository.findAll();
            LocalDate now = LocalDate.now();
            int updatedCount = 0;

            for (CourseRun run : runs) {
                // Only migrate if status is null or empty (not yet migrated)
                if (run.getStatus() == null || run.getStatus().isEmpty()) {
                    String newStatus;
                    if (now.isAfter(run.getEndDate())) {
                        newStatus = "completed";
                    } else {
                        newStatus = "active";
                    }
                    jdbcTemplate.update(
                            "UPDATE course_runs SET status = ? WHERE id = ?",
                            newStatus, run.getId());
                    updatedCount++;
                }
            }

            log.info("Course run migration completed. Updated {} runs.", updatedCount);
        };
    }
}