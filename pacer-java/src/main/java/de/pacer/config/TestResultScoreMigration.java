package de.pacer.config;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.annotation.Order;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time historical migration: convert legacy unscaled "points" test results
 * into a 0-100 percentage stored in {@code test_results.score}.
 *
 * <p>Legacy scores were graded out of a per-test scale that was never stored:
 * tests 1, 2, 4, 5 out of 60 points; tests 3 and 6 out of 30. Each existing
 * result is converted with {@code points / divisor * 100}, reached via the
 * result's registration → test relationship (the test's running number).
 *
 * <p>The migration:
 * <ul>
 *   <li>runs automatically on application startup;</li>
 *   <li>is safe against a database that already holds old-shape point rows
 *       (the normal case) and against a fresh database with no legacy column;</li>
 *   <li>is idempotent — a row is converted only while its score is still null,
 *       so re-running never re-divides an already-percentage value, and values
 *       recorded directly as percentages afterwards are left untouched;</li>
 *   <li>leaves rows it cannot confidently convert unconverted and prints a
 *       warning naming them, rather than guessing or clamping.</li>
 * </ul>
 */
@Component
@Order(1000)
public class TestResultScoreMigration implements ApplicationRunner {

    private final JdbcTemplate jdbc;

    public TestResultScoreMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        // A fresh database (schema created by Hibernate from the current entity)
        // has no legacy "points" column, so there is nothing to migrate.
        if (!hasPointsColumn()) {
            return;
        }

        // Only rows that still hold a legacy points value and have not yet been
        // given a percentage score. This is what makes the migration idempotent.
        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT tr.id AS id, tr.points AS points, t.running_number AS rn " +
                "FROM test_results tr " +
                "JOIN test_registrations reg ON reg.id = tr.test_registration_id " +
                "JOIN tests t ON t.id = reg.test_id " +
                "WHERE tr.points IS NOT NULL AND tr.score IS NULL");

        for (Map<String, Object> row : rows) {
            long id = ((Number) row.get("id")).longValue();
            int points = ((Number) row.get("points")).intValue();
            int runningNumber = ((Number) row.get("rn")).intValue();

            Integer divisor = divisorFor(runningNumber);
            if (divisor == null) {
                // Test number outside the known 1-6 range: no known scale.
                // Leave unconverted and surface for manual review.
                System.err.printf(
                        "[TestResultScoreMigration] WARNING: test_result id=%d belongs to " +
                        "test running_number=%d, which has no known point scale (expected 1-6). " +
                        "Leaving its %d points unconverted for manual review.%n",
                        id, runningNumber, points);
                continue;
            }

            double percentage = points / (double) divisor * 100.0;
            jdbc.update("UPDATE test_results SET score = ? WHERE id = ?", percentage, id);

            if (percentage < 0.0 || percentage > 100.0) {
                // The formula is applied as written and the result stored verbatim
                // (never clamped), but a value off the 0-100 scale is a genuine
                // data-quality problem worth flagging.
                System.err.printf(
                        "[TestResultScoreMigration] WARNING: test_result id=%d converted to " +
                        "%.4f%% (%d points on test %d), which is outside 0-100. Stored as-is " +
                        "(not clamped) for manual review.%n",
                        id, percentage, points, runningNumber);
            }
        }
    }

    private Integer divisorFor(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }

    private boolean hasPointsColumn() {
        List<Map<String, Object>> columns = jdbc.queryForList("PRAGMA table_info(test_results)");
        for (Map<String, Object> column : columns) {
            if ("points".equalsIgnoreCase(String.valueOf(column.get("name")))) {
                return true;
            }
        }
        return false;
    }
}
