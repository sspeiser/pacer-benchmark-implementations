package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.ApplicationArguments;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time conversion of test result scores from unscaled points to a percentage.
 *
 * Historically a score was a bare integer whose scale depended on the test's
 * running number: tests 1, 2, 4 and 5 were out of 60 points, tests 3 and 6 out of
 * 30. This runs on startup, converts every not-yet-converted row and clears the
 * old points value so it cannot be converted twice.
 */
@Component
public class TestResultPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultPercentageMigration.class);

    /** Points scale by test running number. Numbers outside this map have no known scale. */
    private static final Map<Integer, Integer> DIVISOR_BY_TEST_NUMBER = Map.of(
            1, 60,
            2, 60,
            3, 30,
            4, 60,
            5, 60,
            6, 30);

    private final JdbcTemplate jdbc;

    public TestResultPercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        if (!hasPointsColumn()) {
            return;  // already migrated away, or a database that never had points
        }

        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT r.id AS id, r.points AS points, t.running_number AS test_number " +
                "FROM test_results r " +
                "JOIN test_registrations tr ON tr.id = r.test_registration_id " +
                "JOIN tests t ON t.id = tr.test_id " +
                "WHERE r.points IS NOT NULL AND r.percentage IS NULL");

        int converted = 0;
        for (Map<String, Object> row : rows) {
            Long id = ((Number) row.get("id")).longValue();
            double points = ((Number) row.get("points")).doubleValue();
            int testNumber = ((Number) row.get("test_number")).intValue();

            Integer divisor = DIVISOR_BY_TEST_NUMBER.get(testNumber);
            if (divisor == null) {
                log.warn("Test result {}: test number {} has no known points scale — " +
                         "leaving its score of {} unconverted, please review by hand.",
                         id, testNumber, (long) points);
                continue;
            }

            double percentage = points / divisor * 100;
            if (percentage < 0 || percentage > 100) {
                log.warn("Test result {}: {} points on test {} converts to {}%, which is outside " +
                         "0-100 — the score was never on that scale. Stored as-is, please review by hand.",
                         id, (long) points, testNumber, percentage);
            }

            jdbc.update("UPDATE test_results SET percentage = ?, points = NULL WHERE id = ?", percentage, id);
            converted++;
        }

        if (converted > 0) {
            log.info("Converted {} test result(s) from points to percentage.", converted);
        }
    }

    private boolean hasPointsColumn() {
        List<Map<String, Object>> columns = jdbc.queryForList("PRAGMA table_info(test_results)");
        return columns.stream().anyMatch(c -> "points".equals(c.get("name")));
    }
}
