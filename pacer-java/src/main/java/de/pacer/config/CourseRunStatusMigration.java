package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.ApplicationArguments;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * One-time migration that adds the status column to course_runs and
 * initializes pre-existing runs with a status based on whether their
 * end date has passed. The four identity attributes (semester, study_program,
 * course_level, instructor_id) are left unset – every pre-existing run
 * starts with Needs review until filled in through the UI.
 */
@Component
public class CourseRunStatusMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunStatusMigration.class);
    private static final LocalDate TODAY = LocalDate.now();

    private final JdbcTemplate jdbc;

    public CourseRunStatusMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        // Check if status column exists – if it does, migration already ran.
        if (hasStatusColumn()) {
            return;
        }

        log.info("Running course_run status migration...");

        // Add the four new identity columns + status column.
        // SQLite supports ALTER TABLE ADD COLUMN IF NOT EXISTS in recent versions,
        // but to be safe we guard on has*Column() checks below.
        
        // We already know status doesn't exist; check others individually for idempotency
        if (!hasColumn("semester")) {
            jdbc.execute("ALTER TABLE course_runs ADD COLUMN semester VARCHAR(255)");
        }
        if (!hasColumn("study_program")) {
            jdbc.execute("ALTER TABLE course_runs ADD COLUMN study_program VARCHAR(255)");
        }
        if (!hasColumn("course_level")) {
            jdbc.execute("ALTER TABLE course_runs ADD COLUMN course_level VARCHAR(255)");
        }
        if (!hasColumn("instructor_id")) {
            jdbc.execute("ALTER TABLE course_runs ADD COLUMN instructor_id BIGINT");
        }
        // status column – use TEXT for SQLite compatibility with VARCHAR
        jdbc.execute("ALTER TABLE course_runs ADD COLUMN status VARCHAR(255)");

        // Set default: Completed if end_date < today, Active otherwise.
        // Format dates as YYYY-MM-DD for SQLite comparison.
        String todayStr = TODAY.toString();
        int updated = jdbc.update(
                "UPDATE course_runs SET status = CASE " +
                        "WHEN end_date < ? THEN 'completed' " +
                        "ELSE 'active' END" +
                        "WHERE status IS NULL",
                todayStr);

        log.info("Course run status migration complete – {} runs updated.", updated);
    }

    private boolean hasColumn(String columnName) {
        return hasStatusColumn(columnName);
    }

    private boolean hasStatusColumn() {
        return hasStatusColumn("status");
    }

    private boolean hasStatusColumn(String columnName) {
        List<Map<String, Object>> columns = jdbc.queryForList("PRAGMA table_info(course_runs)");
        return columns.stream().anyMatch(c -> columnName.equals(c.get("name")));
    }
}
