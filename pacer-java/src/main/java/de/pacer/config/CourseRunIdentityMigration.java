package de.pacer.config;

import org.springframework.boot.CommandLineRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.JdbcTemplate;

/** Brings databases created before course-run identity fields into the new shape. */
@Configuration
public class CourseRunIdentityMigration {
    @Bean
    CommandLineRunner migrateCourseRunIdentity(JdbcTemplate jdbc) {
        return args -> {
            // Hibernate creates the nullable columns for current installations.  Only old
            // rows have a null status, so this is safe to repeat and never alters identity data.
            jdbc.update("UPDATE course_runs SET status = CASE WHEN date(end_date) < date('now') THEN 'completed' ELSE 'active' END " +
                    "WHERE status IS NULL OR status = ''");
        };
    }
}
