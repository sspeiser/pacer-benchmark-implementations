package de.pacer.config;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/** Backfills only the status of runs created before identity fields existed. */
@Component
public class CourseRunMigration implements ApplicationRunner {
    private final JdbcTemplate jdbc;
    public CourseRunMigration(JdbcTemplate jdbc) { this.jdbc = jdbc; }
    @Override public void run(ApplicationArguments args) {
        jdbc.update("UPDATE course_runs SET status = CASE WHEN end_date < date('now') THEN 'completed' ELSE 'active' END WHERE status IS NULL");
    }
}
