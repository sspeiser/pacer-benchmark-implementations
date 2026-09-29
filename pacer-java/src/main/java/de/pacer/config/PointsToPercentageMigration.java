package de.pacer.config;

import jakarta.annotation.PostConstruct;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time migration: converts the legacy unscaled "points" score on test_results
 * into a percentage (0-100) based on the historical scale of the test it belongs to
 * (running number within its course): tests 1, 2, 4 and 5 were out of 60 points,
 * tests 3 and 6 out of 30.
 *
 * Runs on application startup, is safe against a database that already holds test
 * results in the old shape (the normal case), and is idempotent (tracked via the
 * app_migrations table, so it never converts the same rows twice).
 */
@Component
public class PointsToPercentageMigration {

    private static final String MIGRATION_NAME = "points_to_percentage";

    private final JdbcTemplate jdbcTemplate;

    public PointsToPercentageMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @PostConstruct
    public void migrate() {
        Boolean tableExists = jdbcTemplate.queryForObject(
                "SELECT name IS NOT NULL FROM sqlite_master WHERE type = 'table' AND name = 'test_results'",
                Boolean.class);
        if (tableExists == null || !tableExists) {
            return; // no test_results table yet (fresh install) — nothing to migrate
        }

        jdbcTemplate.execute("CREATE TABLE IF NOT EXISTS app_migrations (name TEXT PRIMARY KEY)");
        Integer applied = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM app_migrations WHERE name = ?",
                Integer.class, MIGRATION_NAME);
        if (applied != null && applied > 0) {
            return; // already migrated
        }

        List<String> columns = jdbcTemplate.queryForList(
                "SELECT name FROM pragma_table_info('test_results')", String.class);

        boolean hasPoints = columns.contains("points");
        boolean hasPercentage = columns.contains("percentage");

        if (!hasPercentage) {
            // Fallback for when we run before the JPA schema tool adds the column.
            jdbcTemplate.execute("ALTER TABLE test_results ADD COLUMN percentage double");
        }

        if (hasPoints) {
            List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                    "SELECT tr.id AS result_id, tr.points AS points, t.running_number AS running_number "
                            + "FROM test_results tr "
                            + "JOIN test_registrations reg ON reg.id = tr.test_registration_id "
                            + "JOIN tests t ON t.id = reg.test_id "
                            + "WHERE tr.points IS NOT NULL");

            for (Map<String, Object> row : rows) {
                Long resultId = ((Number) row.get("result_id")).longValue();
                int points = ((Number) row.get("points")).intValue();
                int runningNumber = ((Number) row.get("running_number")).intValue();

                Integer divisor = scaleForRunningNumber(runningNumber);
                if (divisor == null) {
                    System.err.println("[pacer][migration] WARNING: test result " + resultId
                            + " (points=" + points + ", test running number " + runningNumber
                            + ") has a test number outside 1-6: no known scale. Left UNCONVERTED — review by hand.");
                    continue;
                }

                // Apply the formula as written; do NOT clamp out-of-range values.
                double percentage = points / (double) divisor * 100.0;
                if (percentage < 0 || percentage > 100) {
                    System.err.println("[pacer][migration] WARNING: test result " + resultId
                            + " (points=" + points + ", test running number " + runningNumber
                            + ") converts to " + percentage
                            + "% which is outside 0-100. Stored as-is — data-quality problem, not clamped. Review by hand.");
                }
                jdbcTemplate.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, resultId);
            }
            // Rows with null points (not yet graded) stay null — the migration does not invent a value.
        }

        jdbcTemplate.update("INSERT INTO app_migrations (name) VALUES (?)", MIGRATION_NAME);
        System.out.println("[pacer][migration] points_to_percentage applied");
    }

    /** Historical scale: tests 3 and 6 out of 30 points, tests 1, 2, 4 and 5 out of 60. */
    private Integer scaleForRunningNumber(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }
}
