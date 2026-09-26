package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import jakarta.annotation.PostConstruct;
import java.util.List;
import java.util.Map;

/**
 * One-time migration that converts test result scores from points to percentage.
 * 
 * The conversion uses the test's running number (sequence within its course) to determine
 * the divisor: tests 1,2,4,5 use 60; tests 3,6 use 30. Scores for test numbers outside
 * 1-6 are left unconverted with a warning.
 * 
 * The migration is idempotent — safe to run multiple times. It checks whether
 * there's still data in the old 'points' column to convert.
 */
@Component
public class TestResultMigration {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigration.class);

    private final JdbcTemplate jdbc;

    public TestResultMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @PostConstruct
    public void migrate() {
        try {
            // Check if the old 'points' column still exists with data to migrate.
            // If all rows already have percentage set (and points is null or column doesn't exist), skip.
            boolean hasPointsColumn = hasColumn("test_results", "points");
            
            if (!hasPointsColumn) {
                log.info("No 'points' column in test_results. Migration not needed.");
                return;
            }

            // Check if there are any rows with a points value that needs conversion
            String checkSql = """
                SELECT COUNT(*) FROM test_results WHERE points IS NOT NULL AND percentage IS NULL
                """;
            try {
                Integer pendingRowCount = jdbc.queryForObject(checkSql, Integer.class);
                if (pendingRowCount == null || pendingRowCount == 0) {
                    log.info("No rows need migration (all points already converted or no points data). Skipping.");
                    return;
                }
                log.info("Found {} row(s) needing conversion from points to percentage.", pendingRowCount);
            } catch (Exception e) {
                // If check fails, try migrating anyway - some rows might have percentage already
                log.debug("Could not check migration status, attempting migration anyway.", e);
            }

            // Get all test results with their test running numbers where points is NOT NULL and percentage IS NULL
            String selectSql = """
                SELECT tr.id, tr.points, t.running_number
                FROM test_results AS tr
                JOIN test_registrations AS tre ON tr.test_registration_id = tre.id
                JOIN tests AS t ON tre.test_id = t.id
                WHERE tr.points IS NOT NULL AND tr.percentage IS NULL
                """;

            List<Map<String, Object>> rows = jdbc.queryForList(selectSql);

            if (rows.isEmpty()) {
                log.info("No unconverted rows found.");
                return;
            }

            for (Map<String, Object> row : rows) {
                Long id = ((Number) row.get("id")).longValue();
                Integer points = ((Number) row.get("points")).intValue();
                int runningNumber = ((Number) row.get("running_number")).intValue();

                Double divisor = getDivisorForRunningNumber(runningNumber);
                
                // If outside known range (1-6), skip and warn
                if (divisor == null) {
                    log.warn("Test result #{} has test running_number={} with no known scale. " +
                            "Not converting — requires manual review. Raw points={}.", 
                            id, runningNumber, points);
                    continue;
                }

                double percentage = points * 100.0 / divisor;

                // Warn about out-of-range percentages (data quality issue - do NOT clamp)
                if (percentage < 0 || percentage > 100) {
                    log.warn("Test result #{} converts to {}% which is outside 0-100 range. " +
                            "Raw points={} on test running_number={} (divisor={}). This indicates data-quality issue.",
                            id, percentage, points, runningNumber, divisor);
                }

                String updateSql = "UPDATE test_results SET percentage = ? WHERE id = ?";
                jdbc.update(updateSql, percentage, id);
            }

            log.info("Migration completed: processed {} rows with non-null points.", rows.size());

        } catch (Exception e) {
            log.error("Test result migration encountered an error", e);
            // Don't throw - allow app to continue even if migration partially fails
            // The spec says it must be safe, not that it must succeed at all costs
        }
    }

    /**
     * Returns the divisor for a given test running number.
     * Tests 1,2,4,5 use divisor 60; tests 3,6 use divisor 30.
     * Returns null for unknown test numbers (outside 1-6).
     */
    private Double getDivisorForRunningNumber(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60.0;
            case 3, 6 -> 30.0;
            default -> null; // unknown, no scale defined
        };
    }

    private boolean hasColumn(String tableName, String columnName) {
        try {
            // SQLite pragma - use direct query without named parameters
            List<Map<String, Object>> columns = jdbc.queryForList(
                "SELECT name FROM pragma_table_info(\"" + tableName + "\") WHERE name = \"" + columnName + "\"");
            return !columns.isEmpty();
        } catch (Exception e) {
            // Column doesn't exist or error occurred
            log.debug("Could not check for column {} in table {}, assuming no", columnName, tableName);
            return false;
        }
    }
}
