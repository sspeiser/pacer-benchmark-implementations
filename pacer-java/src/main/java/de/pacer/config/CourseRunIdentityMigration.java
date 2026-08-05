package de.pacer.config;

import org.springframework.boot.CommandLineRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.JdbcTemplate;

/** Adds identity columns without inventing identity data for existing runs. */
@Configuration
public class CourseRunIdentityMigration {
    @Bean
    CommandLineRunner migrateCourseRunIdentity(JdbcTemplate jdbc) {
        return args -> {
            addColumnIfMissing(jdbc, "semester", "TEXT");
            addColumnIfMissing(jdbc, "study_program", "TEXT");
            addColumnIfMissing(jdbc, "course_level", "TEXT");
            addColumnIfMissing(jdbc, "instructor_id", "INTEGER");
            addColumnIfMissing(jdbc, "status", "TEXT");
            // Only old rows have no status.  Never overwrite an administrator's choice.
            jdbc.update("UPDATE course_runs SET status = CASE WHEN end_date < date('now') THEN 'completed' ELSE 'active' END " +
                    "WHERE status IS NULL OR status = ''");
        };
    }

    private void addColumnIfMissing(JdbcTemplate jdbc, String column, String definition) {
        boolean present = jdbc.queryForList("PRAGMA table_info(course_runs)").stream()
                .anyMatch(row -> column.equals(row.get("name")));
        if (!present) jdbc.execute("ALTER TABLE course_runs ADD COLUMN " + column + " " + definition);
    }
}
