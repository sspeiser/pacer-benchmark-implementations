package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time historical migration: test results used to store a bare "points" value
 * on a per-test scale (tests 1,2,4,5 out of 60; tests 3,6 out of 30). Results are now
 * stored as a 0-100 percentage directly. Converts any pre-existing points into the
 * new percentage column; safe to run on every startup since it only touches rows
 * that still have points but no percentage yet.
 */
@Component
public class TestResultPercentageMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultPercentageMigration.class);

    private static final Map<Integer, Integer> SCALE_BY_TEST_NUMBER = Map.of(
            1, 60,
            2, 60,
            3, 30,
            4, 60,
            5, 60,
            6, 30
    );

    private final JdbcTemplate jdbcTemplate;

    public TestResultPercentageMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(String... args) {
        if (!hasLegacyPointsColumn()) {
            return;
        }

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT tr.id AS id, tr.points AS points, t.running_number AS running_number " +
                "FROM test_results tr " +
                "JOIN test_registrations treg ON tr.test_registration_id = treg.id " +
                "JOIN tests t ON treg.test_id = t.id " +
                "WHERE tr.points IS NOT NULL AND tr.percentage IS NULL");

        for (Map<String, Object> row : rows) {
            long id = ((Number) row.get("id")).longValue();
            double points = ((Number) row.get("points")).doubleValue();
            int runningNumber = ((Number) row.get("running_number")).intValue();

            Integer divisor = SCALE_BY_TEST_NUMBER.get(runningNumber);
            if (divisor == null) {
                log.warn("test_results.id={}: test number {} has no known point scale; left unconverted for manual review.",
                        id, runningNumber);
                continue;
            }

            double percentage = points / divisor * 100.0;
            if (percentage < 0 || percentage > 100) {
                log.warn("test_results.id={}: converted percentage {} falls outside 0-100 (points={}, divisor={}); " +
                        "storing as-is for manual review.", id, percentage, points, divisor);
            }
            jdbcTemplate.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, id);
        }
    }

    private boolean hasLegacyPointsColumn() {
        List<Map<String, Object>> columns = jdbcTemplate.queryForList("PRAGMA table_info(test_results)");
        return columns.stream().anyMatch(c -> "points".equalsIgnoreCase(String.valueOf(c.get("name"))));
    }
}
