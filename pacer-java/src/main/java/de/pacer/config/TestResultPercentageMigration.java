package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Map;

/** One-time conversion of test result points from their historical scales to percentages. */
@Component
public class TestResultPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultPercentageMigration.class);
    private static final String MIGRATION = "test_result_points_to_percentage_v1";

    private final JdbcTemplate jdbc;

    public TestResultPercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        jdbc.execute("CREATE TABLE IF NOT EXISTS pacer_schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)");
        Integer applied = jdbc.queryForObject(
                "SELECT COUNT(*) FROM pacer_schema_migrations WHERE name = ?", Integer.class, MIGRATION);
        if (applied != null && applied > 0) return;

        // A newly-created database never had the old points column and needs no conversion.
        boolean hasPointsColumn = jdbc.queryForList("PRAGMA table_info(test_results)").stream()
                .anyMatch(column -> "points".equalsIgnoreCase(String.valueOf(column.get("name"))));
        if (hasPointsColumn) {
            List<Map<String, Object>> oldResults = jdbc.queryForList("""
                    SELECT r.id, r.points, t.running_number
                    FROM test_results r
                    JOIN test_registrations tr ON tr.id = r.test_registration_id
                    JOIN tests t ON t.id = tr.test_id
                    WHERE r.points IS NOT NULL
                    """);
            for (Map<String, Object> row : oldResults) {
                long id = ((Number) row.get("id")).longValue();
                int testNumber = ((Number) row.get("running_number")).intValue();
                double points = ((Number) row.get("points")).doubleValue();
                Integer divisor = switch (testNumber) {
                    case 1, 2, 4, 5 -> 60;
                    case 3, 6 -> 30;
                    default -> null;
                };
                if (divisor == null) {
                    log.warn("Test result {} was not converted: test number {} has no known point scale", id, testNumber);
                    continue;
                }

                double percentage = points / divisor * 100.0;
                jdbc.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, id);
                if (percentage < 0 || percentage > 100) {
                    log.warn("Test result {} converted to out-of-range percentage {} and requires review", id, percentage);
                }
            }
            log.info("Converted {} historical test-result score(s) from points to percentages", oldResults.size());
        }

        jdbc.update("INSERT INTO pacer_schema_migrations(name, applied_at) VALUES (?, datetime('now'))", MIGRATION);
    }
}
