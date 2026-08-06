package de.pacer.config;

import org.springframework.boot.CommandLineRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time historical migration: test results used to store a raw "points"
 * score whose scale depended on the test's running number (1/2/4/5 -> out of
 * 60, 3/6 -> out of 30). Results are now stored as a 0-100 percentage
 * (column "percentage"), independent of any per-test scale.
 * <p>
 * This runs on every application startup. It is safe to run against a
 * database that never had a "points" column (nothing to do), and idempotent:
 * once a row has been converted (percentage IS NOT NULL) it is left alone.
 */
@Component
public class LegacyTestScoreMigration implements CommandLineRunner {

    private static final Map<Integer, Integer> DIVISOR_BY_TEST_NUMBER = Map.of(
            1, 60,
            2, 60,
            3, 30,
            4, 60,
            5, 60,
            6, 30
    );

    private final JdbcTemplate jdbcTemplate;

    public LegacyTestScoreMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(String... args) {
        if (!hasColumn("test_results", "points")) {
            // Fresh schema (or already dropped) — nothing legacy to convert.
            return;
        }

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT tr.id AS result_id, tr.points AS points, t.running_number AS running_number " +
                "FROM test_results tr " +
                "JOIN test_registrations reg ON tr.test_registration_id = reg.id " +
                "JOIN tests t ON reg.test_id = t.id " +
                "WHERE tr.points IS NOT NULL AND tr.percentage IS NULL");

        for (Map<String, Object> row : rows) {
            long resultId = ((Number) row.get("result_id")).longValue();
            double points = ((Number) row.get("points")).doubleValue();
            int runningNumber = ((Number) row.get("running_number")).intValue();

            Integer divisor = DIVISOR_BY_TEST_NUMBER.get(runningNumber);
            if (divisor == null) {
                System.out.println("WARNING: test_results.id=" + resultId
                        + " belongs to a test with running_number=" + runningNumber
                        + ", which has no known points scale. Left unconverted for manual review.");
                continue;
            }

            double percentage = points / divisor * 100;
            if (percentage < 0 || percentage > 100) {
                System.out.println("WARNING: test_results.id=" + resultId
                        + " converts to an out-of-range percentage (" + percentage
                        + "). Storing as-is; the original score was not on the scale it claims.");
            }

            jdbcTemplate.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, resultId);
        }
    }

    private boolean hasColumn(String table, String column) {
        return Boolean.TRUE.equals(jdbcTemplate.query("PRAGMA table_info(" + table + ")", rs -> {
            while (rs.next()) {
                if (column.equalsIgnoreCase(rs.getString("name"))) {
                    return true;
                }
            }
            return false;
        }));
    }
}
