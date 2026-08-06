package de.pacer.config;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import java.util.List;
import java.util.Map;

/** Gives legacy runs their status without inventing any identity data. */
@Component
public class CourseRunMigration implements ApplicationRunner {
    private final JdbcTemplate jdbc;
    public CourseRunMigration(JdbcTemplate jdbc) { this.jdbc = jdbc; }

    @Override public void run(ApplicationArguments args) {
        addColumnIfMissing("semester", "TEXT");
        addColumnIfMissing("study_program", "TEXT");
        addColumnIfMissing("course_level", "TEXT");
        addColumnIfMissing("instructor_id", "INTEGER");
        addColumnIfMissing("status", "TEXT");
        jdbc.update("UPDATE course_runs SET status = CASE WHEN end_date < date('now') THEN 'completed' ELSE 'active' END WHERE status IS NULL OR status = ''");
    }

    private void addColumnIfMissing(String name, String type) {
        List<Map<String,Object>> columns = jdbc.queryForList("PRAGMA table_info(course_runs)");
        boolean found = columns.stream().anyMatch(c -> name.equals(c.get("name")));
        if (!found) jdbc.execute("ALTER TABLE course_runs ADD COLUMN " + name + " " + type);
    }
}
