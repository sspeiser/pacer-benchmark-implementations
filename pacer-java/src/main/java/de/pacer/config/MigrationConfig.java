package de.pacer.config;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import org.springframework.boot.ApplicationRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import javax.sql.DataSource;
import java.time.LocalDate;

/**
 * Ensures new columns exist on existing tables and migrates status values.
 */
@Configuration
public class MigrationConfig {

    @Bean
    public ApplicationRunner migrationRunner(DataSource dataSource, CourseRunRepository courseRunRepository) {
        return args -> {
            // Add columns that may not exist (import.sql might skip them via IF NOT EXISTS).
            String[] columnDefs = {
                "ALTER TABLE course_runs ADD COLUMN semester VARCHAR(255)",
                "ALTER TABLE course_runs ADD COLUMN study_program VARCHAR(255)",
                "ALTER TABLE course_runs ADD COLUMN course_level VARCHAR(255)",
                "ALTER TABLE course_runs ADD COLUMN instructor_id BIGINT",
                "ALTER TABLE course_runs ADD COLUMN status VARCHAR(9) DEFAULT 'ACTIVE'",
                "ALTER TABLE test_results ADD COLUMN points DOUBLE"
            };

            for (String sql : columnDefs) {
                try {
                    dataSource.getConnection().createStatement().execute(sql);
                } catch (Exception e) {
                    // Column may already exist.
                }
            }

            // Migrate existing runs' status: COMPLETED if end_date passed, ACTIVE otherwise.
            LocalDate today = LocalDate.now();
            for (CourseRun run : courseRunRepository.findAll()) {
                LocalDate endDate = run.getEndDate();
                CourseRun.Status expected = (endDate != null && !endDate.isAfter(today))
                        ? CourseRun.Status.COMPLETED
                        : CourseRun.Status.ACTIVE;
                if (run.getStatus() == null || run.getStatus() != expected) {
                    run.setStatus(expected);
                    courseRunRepository.save(run);
                }
            }
        };
    }
}
