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
 * One-time historical migration: test results used to be stored as a bare
 * "points" value whose scale (out of 60 for tests 1/2/4/5, out of 30 for
 * tests 3/6) was tribal knowledge. Every result is now a percentage (0-100)
 * stored in the {@code score} column.
 *
 * <p>This runs on normal application startup and is safe against a database that
 * already holds results in the old shape (the normal case). It is idempotent:
 * a row is only converted when it still has an old {@code points} value and no
 * {@code score} yet, so re-running never double-converts and never touches rows
 * recorded after the migration (which are entered directly as percentages).
 */
@Component
public class TestResultScoreMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultScoreMigration.class);

    private final JdbcTemplate jdbc;

    public TestResultScoreMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        if (!hasLegacyPointsColumn()) {
            return; // fresh schema with no legacy data — nothing to convert
        }

        // Only rows that still carry an old points value and have not yet been
        // converted to a percentage. This makes the migration idempotent.
        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT tr.id AS id, tr.points AS points, t.running_number AS running_number " +
                "FROM test_results tr " +
                "JOIN test_registrations reg ON tr.test_registration_id = reg.id " +
                "JOIN tests t ON reg.test_id = t.id " +
                "WHERE tr.score IS NULL AND tr.points IS NOT NULL");

        for (Map<String, Object> row : rows) {
            Long id = ((Number) row.get("id")).longValue();
            int points = ((Number) row.get("points")).intValue();
            int testNumber = ((Number) row.get("running_number")).intValue();

            Integer divisor = divisorFor(testNumber);
            if (divisor == null) {
                // No known scale for this test number: leave the row unconverted
                // (score stays null) and surface it for review by hand.
                log.warn("TestResult id={} has test number {} outside 1-6 with no known scale; " +
                         "leaving points={} unconverted for manual review.", id, testNumber, points);
                continue;
            }

            double percentage = (double) points / divisor * 100.0;
            if (percentage < 0 || percentage > 100) {
                // A genuine data-quality problem: the score was never on the
                // scale it claims. Store what the formula produces (do NOT clamp)
                // and surface it.
                log.warn("TestResult id={} (test {}, points={}) converts to {}%, outside 0-100; " +
                         "storing as-is for review.", id, testNumber, points, percentage);
            }

            jdbc.update("UPDATE test_results SET score = ? WHERE id = ?", percentage, id);
        }

        if (!rows.isEmpty()) {
            log.info("Converted {} legacy test result(s) from points to percentage.", rows.size());
        }
    }

    private Integer divisorFor(int testNumber) {
        return switch (testNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }

    private boolean hasLegacyPointsColumn() {
        List<Map<String, Object>> cols = jdbc.queryForList("PRAGMA table_info(test_results)");
        return cols.stream().anyMatch(c -> "points".equals(String.valueOf(c.get("name"))));
    }
}
