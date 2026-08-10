package de.pacer.config;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/** Backfills only the status of runs created before identity fields existed. */
@Component
public class CourseRunIdentityMigration implements ApplicationRunner {

    private final JdbcTemplate jdbc;

    public CourseRunIdentityMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        if (!hasColumn("course_runs", "status")) {
            return;
        }
        jdbc.update("UPDATE course_runs SET status = CASE " +
                "WHEN date(end_date) < date('now') THEN 'completed' ELSE 'active' END " +
                "WHERE status IS NULL OR trim(status) = ''");
    }

    private boolean hasColumn(String table, String column) {
        List<Map<String, Object>> columns = jdbc.queryForList("PRAGMA table_info(" + table + ")");
        return columns.stream().anyMatch(c -> column.equals(c.get("name")));
    }
}
