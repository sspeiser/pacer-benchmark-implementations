package de.pacer.service;

import de.pacer.repository.CourseRunRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * Migration service that adds identity-bearing columns to the course_runs table
 * and populates the status field for pre-existing runs.
 *
 * This runs on application startup and is idempotent — running it a second time
 * changes nothing observable.
 */
@Service
public class CourseRunMigrationService implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunMigrationService.class);

    private static final List<String> COLUMNS_TO_ADD = List.of(
            "semester",
            "study_program",
            "course_level",
            "instructor_id",
            "status"
    );

    private final JdbcTemplate jdbcTemplate;
    private final CourseRunRepository courseRunRepository;

    public CourseRunMigrationService(JdbcTemplate jdbcTemplate,
                                     CourseRunRepository courseRunRepository) {
        this.jdbcTemplate = jdbcTemplate;
        this.courseRunRepository = courseRunRepository;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        // Trigger Hibernate's ddl-auto=update to create any new columns
        try {
            courseRunRepository.count();
        } catch (Exception e) {
            log.warn("Could not trigger Hibernate schema sync: {}", e.getMessage());
        }

        addMissingColumns();
        populateStatusForExistingRuns();

        log.info("Course run migration completed successfully.");
    }

    private void addMissingColumns() {
        List<String> existingColumns = getColumnNames("course_runs");

        for (String col : COLUMNS_TO_ADD) {
            if (!existingColumns.contains(col.toLowerCase())) {
                tryMigrate(buildAlterTableSql(col));
            } else {
                log.debug("Column '{}' already exists in course_runs", col);
            }
        }
    }

    private List<String> getColumnNames(String tableName) {
        try {
            return jdbcTemplate.queryForList(
                    "PRAGMA table_info(" + tableName + ")",
                    Map.class).stream()
                    .map(row -> String.valueOf(row.get("name")).toLowerCase())
                    .toList();
        } catch (Exception e) {
            log.warn("Could not query column names for {}: {}", tableName, e.getMessage());
            return new ArrayList<>();
        }
    }

    private String buildAlterTableSql(String col) {
        return switch (col) {
            case "semester" -> "ALTER TABLE course_runs ADD COLUMN semester TEXT";
            case "study_program" -> "ALTER TABLE course_runs ADD COLUMN study_program TEXT";
            case "course_level" -> "ALTER TABLE course_runs ADD COLUMN course_level TEXT";
            case "instructor_id" -> "ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)";
            case "status" -> "ALTER TABLE course_runs ADD COLUMN status TEXT DEFAULT 'active'";
            default -> throw new IllegalArgumentException("Unknown column: " + col);
        };
    }

    private void populateStatusForExistingRuns() {
        // Set any null/empty statuses to 'active' first
        jdbcTemplate.update(
                "UPDATE course_runs SET status = 'active' WHERE status IS NULL OR status = ''");

        // Mark runs whose end date is in the past as completed
        jdbcTemplate.update(
                "UPDATE course_runs SET status = 'completed' " +
                "WHERE status = 'active' AND end_date < date('now')");
    }

    private void tryMigrate(String sql) {
        try {
            jdbcTemplate.execute(sql);
            log.info("Applied migration: {}", sql);
        } catch (Exception e) {
            log.debug("Migration skipped (column may already exist): {} — {}", sql, e.getMessage());
        }
    }
}
