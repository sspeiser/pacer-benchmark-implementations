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

/** One-time conversion of legacy, test-specific point scores to percentages. */
@Component
public class TestResultPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultPercentageMigration.class);
    private static final String MIGRATION = "test-result-points-to-percentage-v1";

    private final JdbcTemplate jdbcTemplate;

    public TestResultPercentageMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        jdbcTemplate.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)");
        Integer applied = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM schema_migrations WHERE name = ?", Integer.class, MIGRATION);
        if (applied != null && applied > 0) {
            return;
        }

        // A new database has no legacy column. Hibernate has already created the
        // percentage column by the time application runners execute.
        boolean hasPointsColumn = jdbcTemplate.queryForList("PRAGMA table_info(test_results)").stream()
                .anyMatch(column -> "points".equalsIgnoreCase(String.valueOf(column.get("name"))));

        if (hasPointsColumn) {
            List<Map<String, Object>> unknownScale = jdbcTemplate.queryForList("""
                    SELECT r.id, r.points, t.running_number
                    FROM test_results r
                    JOIN test_registrations tr ON tr.id = r.test_registration_id
                    JOIN tests t ON t.id = tr.test_id
                    WHERE r.points IS NOT NULL AND r.percentage IS NULL
                      AND t.running_number NOT BETWEEN 1 AND 6
                    """);
            for (Map<String, Object> row : unknownScale) {
                log.warn("Test result {} was not converted: test number {} has no known point scale (legacy value: {})",
                        row.get("id"), row.get("running_number"), row.get("points"));
            }

            jdbcTemplate.update("""
                    UPDATE test_results
                       SET percentage = points * 100.0 /
                           CASE WHEN (SELECT t.running_number
                                      FROM test_registrations tr
                                      JOIN tests t ON t.id = tr.test_id
                                     WHERE tr.id = test_results.test_registration_id) IN (3, 6)
                                THEN 30.0 ELSE 60.0 END
                     WHERE points IS NOT NULL AND percentage IS NULL
                       AND (SELECT t.running_number
                              FROM test_registrations tr
                              JOIN tests t ON t.id = tr.test_id
                             WHERE tr.id = test_results.test_registration_id) BETWEEN 1 AND 6
                    """);

            List<Map<String, Object>> invalidPercentages = jdbcTemplate.queryForList("""
                    SELECT id, percentage FROM test_results
                    WHERE percentage IS NOT NULL AND (percentage < 0 OR percentage > 100)
                    """);
            for (Map<String, Object> row : invalidPercentages) {
                log.warn("Test result {} converted to an out-of-range percentage {} and requires manual review",
                        row.get("id"), row.get("percentage"));
            }
        }

        jdbcTemplate.update("INSERT INTO schema_migrations(name, applied_at) VALUES (?, datetime('now'))", MIGRATION);
    }
}
