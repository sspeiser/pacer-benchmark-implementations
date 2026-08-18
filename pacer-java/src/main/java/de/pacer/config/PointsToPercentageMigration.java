package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time migration: legacy test results were stored as unscaled points, with the
 * grading scale per test number as tribal knowledge (tests 1, 2, 4 and 5 out of 60,
 * tests 3 and 6 out of 30). This converts every existing points value to a 0-100
 * percentage on the {@code score} column.
 *
 * Rules (per spec):
 * - Results without a recorded score (points NULL) stay ungraded — no value is invented.
 * - Results whose test number has no known scale are left unconverted and surfaced
 *   for manual review instead of guessing.
 * - Results that convert to a value outside 0-100 are stored exactly as computed
 *   (never clamped) and surfaced — the out-of-range value is evidence of a
 *   data-quality problem that must be reviewed by hand.
 *
 * Idempotent: the legacy {@code points} column is dropped after conversion, so on
 * later startups (and fresh databases) there is nothing to do.
 */
@Component
public class PointsToPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(PointsToPercentageMigration.class);

    /** Test number (position within the course) -> total points the test was graded out of. */
    private static final Map<Integer, Integer> DIVISOR_BY_TEST_NUMBER = Map.of(
            1, 60,
            2, 60,
            3, 30,
            4, 60,
            5, 60,
            6, 30
    );

    private final JdbcTemplate jdbc;

    public PointsToPercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        List<String> columns = jdbc.queryForList("PRAGMA table_info(test_results)").stream()
                .map(row -> (String) row.get("name"))
                .toList();
        if (!columns.contains("points")) {
            return; // already migrated, or a fresh database
        }
        if (!columns.contains("score")) {
            jdbc.execute("ALTER TABLE test_results ADD COLUMN score REAL");
        }

        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT r.id AS result_id, r.points AS points, t.running_number AS test_number, u.email AS user_email " +
                "FROM test_results r " +
                "JOIN test_registrations reg ON reg.id = r.test_registration_id " +
                "JOIN tests t ON t.id = reg.test_id " +
                "LEFT JOIN users u ON u.id = reg.user_id " +
                "WHERE r.points IS NOT NULL");

        for (Map<String, Object> row : rows) {
            Object resultId = row.get("result_id");
            double points = ((Number) row.get("points")).doubleValue();
            int testNumber = ((Number) row.get("test_number")).intValue();
            String email = (String) row.get("user_email");

            Integer divisor = DIVISOR_BY_TEST_NUMBER.get(testNumber);
            if (divisor == null) {
                log.warn("Test result {} (user {}, test #{}): {} points cannot be converted - "
                        + "no scale known for this test number. Left unconverted for manual review.",
                        resultId, email, testNumber, points);
                continue;
            }

            double percentage = points * 100.0 / divisor;
            if (percentage < 0 || percentage > 100) {
                log.warn("Test result {} (user {}, test #{}): {} points converts to {}%, "
                        + "outside 0-100. Stored unclamped for manual review.",
                        resultId, email, testNumber, points, percentage);
            }
            jdbc.update("UPDATE test_results SET score = ? WHERE id = ?", percentage, resultId);
        }

        try {
            jdbc.execute("ALTER TABLE test_results DROP COLUMN points");
        } catch (Exception e) {
            // Conversion already persisted; dropping the legacy column is best-effort.
            log.warn("Converted legacy points to percentages but could not drop the points column: {}", e.getMessage());
        }
    }
}
