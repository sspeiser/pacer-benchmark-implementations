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

/** One-time conversion of test result points from the legacy per-test scales. */
@Component
public class TestResultPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultPercentageMigration.class);
    private static final String MIGRATION = "test-results-points-to-percentage-v1";

    private final JdbcTemplate jdbcTemplate;

    public TestResultPercentageMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        jdbcTemplate.execute("CREATE TABLE IF NOT EXISTS pacer_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)");
        Integer applied = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM pacer_migrations WHERE name = ?", Integer.class, MIGRATION);
        if (applied != null && applied > 0) {
            return;
        }

        // On an upgraded database Hibernate has added percentage while retaining the
        // legacy points column. A newly-created database has no points column at all.
        List<String> columns = jdbcTemplate.queryForList("SELECT name FROM pragma_table_info('test_results')", String.class);
        if (columns.contains("points") && columns.contains("percentage")) {
            migrateLegacyRows();
        }

        jdbcTemplate.update(
                "INSERT INTO pacer_migrations(name, applied_at) VALUES (?, datetime('now'))", MIGRATION);
    }

    private void migrateLegacyRows() {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList("""
                SELECT result.id, result.points, test.running_number
                  FROM test_results result
                  JOIN test_registrations registration ON registration.id = result.test_registration_id
                  JOIN tests test ON test.id = registration.test_id
                 WHERE result.points IS NOT NULL AND result.percentage IS NULL
                """);

        for (Map<String, Object> row : rows) {
            long id = ((Number) row.get("id")).longValue();
            double points = ((Number) row.get("points")).doubleValue();
            int testNumber = ((Number) row.get("running_number")).intValue();
            Integer divisor = switch (testNumber) {
                case 1, 2, 4, 5 -> 60;
                case 3, 6 -> 30;
                default -> null;
            };

            if (divisor == null) {
                // Retain the original number so it remains visible for manual review;
                // no unsupported scale is guessed.
                jdbcTemplate.update("UPDATE test_results SET percentage = ? WHERE id = ?", points, id);
                log.warn("Test result {} was not converted: test number {} has no known points scale", id, testNumber);
                continue;
            }

            double percentage = points / divisor * 100.0;
            jdbcTemplate.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, id);
            if (percentage < 0.0 || percentage > 100.0) {
                log.warn("Test result {} converted to out-of-range percentage {} (test number {}, legacy points {})",
                        id, percentage, testNumber, points);
            }
        }
    }
}
