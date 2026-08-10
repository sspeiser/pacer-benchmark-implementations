package de.pacer.config;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/** Brings legacy course runs into the identity-bearing shape without inventing identity data. */
@Component
public class CourseRunIdentityMigration implements ApplicationRunner {

    private final JdbcTemplate jdbc;

    public CourseRunIdentityMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        if (!hasColumn("status")) {
            return;
        }
        jdbc.update("UPDATE course_runs SET status = CASE WHEN end_date < ? THEN 'completed' ELSE 'active' END " +
                    "WHERE status IS NULL OR status = ''", LocalDate.now().toString());
    }

    private boolean hasColumn(String column) {
        List<Map<String, Object>> columns = jdbc.queryForList("PRAGMA table_info(course_runs)");
        return columns.stream().anyMatch(c -> column.equals(c.get("name")));
    }
}
