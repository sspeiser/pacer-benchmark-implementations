package de.pacer.config;

import org.springframework.boot.CommandLineRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.JdbcTemplate;

/** Gives old runs their only safely derivable identity value: their status. */
@Configuration
public class CourseRunIdentityMigration {
    @Bean
    CommandLineRunner migrateCourseRunIdentity(JdbcTemplate jdbc) {
        return args -> {
            // Hibernate has added the nullable columns before command-line runners run.
            // Only untouched rows are considered, making this safe to repeat.
            jdbc.update("UPDATE course_runs SET status = CASE WHEN end_date < date('now') THEN 'completed' ELSE 'active' END WHERE status IS NULL");
        };
    }
}
