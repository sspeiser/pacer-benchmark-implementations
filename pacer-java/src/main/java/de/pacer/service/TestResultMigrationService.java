package de.pacer.service;

import jakarta.annotation.PostConstruct;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Map;

/**
 * Migrates test result scores from raw points to percentages.
 * 
 * Historical scale:
 * - Tests with running_number 1, 2, 4, 5 → divisor 60
 * - Tests with running_number 3, 6 → divisor 30
 * 
 * After migration: scores are stored as 0-100 percentage.
 * New scores are entered directly as percentages.
 */
@Service
public class TestResultMigrationService {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigrationService.class);

    private final JdbcTemplate jdbcTemplate;

    public TestResultMigrationService(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /**
     * Returns the divisor for a given test running number.
     * Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30.
     */
    private static int getDivisor(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> -1; // unknown scale
        };
    }

    @PostConstruct
    @Transactional
    public void migratePointsToPercentage() {
        log.info("Running test result migration: points → percentage");

        // Check if there's a 'points' column that needs migrating
        List<Map<String, Object>> columns = jdbcTemplate.queryForList(
                "SELECT name FROM pragma_table_info('test_results')");
        
        boolean hasPointsColumn = columns.stream()
                .anyMatch(c -> "points".equals(c.get("name")));

        if (!hasPointsColumn) {
            log.info("No 'points' column found in test_results - migration not needed.");
            return;
        }

        // Gather results with non-null points, joining through test_registration to get running_number
        String sql = """
                SELECT tr_result.id AS result_id, 
                       tr_result.points AS old_points, 
                       t.running_number,
                       CASE t.running_number
                           WHEN 1 THEN 60
                           WHEN 2 THEN 60
                           WHEN 3 THEN 30
                           WHEN 4 THEN 60
                           WHEN 5 THEN 60
                           WHEN 6 THEN 30
                           ELSE -1
                       END AS divisor
                FROM test_results tr_result
                JOIN test_registrations reg ON reg.id = tr_result.test_registration_id
                JOIN tests t ON t.id = reg.test_id
                WHERE tr_result.points IS NOT NULL
                """;

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(sql);

        if (rows.isEmpty()) {
            log.info("No test results with points values to convert.");
            return;
        }

        log.info("Found {} test results with points values to convert.", rows.size());

        int convertedCount = 0;
        int unknownScaleCount = 0;
        List<String> outOfRangeWarnings = new java.util.ArrayList<>();

        for (var row : rows) {
            Long resultId = ((Number) row.get("result_id")).longValue();
            Integer oldPoints = ((Number) row.get("old_points")).intValue();
            Integer runningNumber = ((Number) row.get("running_number")).intValue();
            Integer divisor = ((Number) row.get("divisor")).intValue();

            // Unknown scale - leave unconverted, log warning
            if (divisor == -1) {
                log.warn(
                    "Result ID {} has points={} on test running_number={} (no known scale). Left unconverted for manual review.",
                    resultId, oldPoints, runningNumber);
                unknownScaleCount++;
                continue;
            }

            double percentage = (double) oldPoints / divisor * 100.0;

            // Update the row: clear points and set percentage
            jdbcTemplate.update(
                "UPDATE test_results SET points = NULL, percentage = ? WHERE id = ?",
                percentage, resultId);

            convertedCount++;

            if (percentage < 0 || percentage > 100) {
                outOfRangeWarnings.add(String.format(
                    "Result ID %d: old_points=%d with divisor=%d converts to %.2f%% (outside 0-100, data quality issue)",
                    resultId, oldPoints, divisor, percentage));
            }
        }

        // Clear out remaining points rows that had null originally or were skipped
        // These just need their points column cleared for consistency
        
        log.info("Migration complete: {} results converted, {} left unconverted (unknown scale).",
                convertedCount, unknownScaleCount);

        if (!outOfRangeWarnings.isEmpty()) {
            log.warn("{} results converted to out-of-range percentages:", outOfRangeWarnings.size());
            for (String warning : outOfRangeWarnings) {
                log.warn("  {}", warning);
            }
        }
    }
}
