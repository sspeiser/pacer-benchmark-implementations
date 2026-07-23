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
 * One-time historical migration: convert legacy unscaled test-result "points"
 * into a 0-100 percentage stored in {@code test_results.score_percentage}.
 *
 * <p>The old scale was tribal knowledge — tests 1, 2, 4, 5 were out of 60
 * points; tests 3 and 6 out of 30. Each row is converted with
 * {@code points / divisor * 100}, reached via its registration → test
 * relationship (the test's running number within its course).
 *
 * <p>Runs automatically on startup and is safe against a database that already
 * holds results in the old shape (the normal case) as well as a fresh database
 * that never had a {@code points} column. It is idempotent: a row is converted
 * only when it still has a legacy {@code points} value and no
 * {@code score_percentage} yet, so re-running touches nothing already migrated.
 * Rows whose test number falls outside 1-6, or whose converted value falls
 * outside 0-100, are surfaced as warnings and left for manual review rather than
 * guessed at or clamped.
 */
@Component
public class ScorePercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(ScorePercentageMigration.class);

    private final JdbcTemplate jdbc;

    public ScorePercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    /** Divisor (points scale) for a test's running number, or null if unknown. */
    private static Integer divisorFor(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }

    @Override
    public void run(ApplicationArguments args) {
        if (!legacyPointsColumnExists()) {
            // Fresh schema created directly in the new shape — nothing to migrate.
            return;
        }

        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT tr.id AS id, tr.points AS points, t.running_number AS rn " +
                "FROM test_results tr " +
                "JOIN test_registrations reg ON reg.id = tr.test_registration_id " +
                "JOIN tests t ON t.id = reg.test_id " +
                "WHERE tr.points IS NOT NULL AND tr.score_percentage IS NULL");

        int converted = 0;
        for (Map<String, Object> row : rows) {
            long id = ((Number) row.get("id")).longValue();
            int points = ((Number) row.get("points")).intValue();
            int runningNumber = ((Number) row.get("rn")).intValue();

            Integer divisor = divisorFor(runningNumber);
            if (divisor == null) {
                // No known scale for this test number — leave unconverted for review.
                log.warn("Test result {} has test number {} outside 1-6; no known scale. "
                        + "Leaving points={} unconverted for manual review.", id, runningNumber, points);
                continue;
            }

            double percentage = (double) points / divisor * 100.0;
            if (percentage < 0 || percentage > 100) {
                // Do not clamp: the score was never on the scale it claims. Store
                // the honest value and surface the data-quality problem.
                log.warn("Test result {} (test number {}) converts to {}% from points={}, "
                        + "which is outside 0-100. Storing as-is for manual review.",
                        id, runningNumber, percentage, points);
            }

            jdbc.update("UPDATE test_results SET score_percentage = ? WHERE id = ?", percentage, id);
            converted++;
        }

        if (converted > 0) {
            log.info("Migrated {} legacy test-result points value(s) to a percentage.", converted);
        }
    }

    private boolean legacyPointsColumnExists() {
        List<Map<String, Object>> columns = jdbc.queryForList("PRAGMA table_info(test_results)");
        return columns.stream().anyMatch(c -> "points".equals(c.get("name")));
    }
}
