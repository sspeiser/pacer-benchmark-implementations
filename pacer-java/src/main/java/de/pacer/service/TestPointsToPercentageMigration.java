package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import org.springframework.boot.CommandLineRunner;
import java.util.List;
import java.util.Map;

/**
 * Migration component that converts the old "points" integer column to "percentage" (Double 0-100).
 * Runs as a CommandLineRunner AFTER Hibernate schema update is complete.
 *
 * Divisors by test running_number:
 * - Tests 1,2,4,5: divisor=60
 * - Tests 3,6: divisor=30
 */
@Component
public class TestPointsToPercentageMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(TestPointsToPercentageMigration.class);

    @Autowired
    private JdbcTemplate jdbcTemplate;

    // Divisors for test running numbers
    private static final Map<Integer, Double> DIVISORS = Map.of(
            1, 60.0,
            2, 60.0,
            3, 30.0,
            4, 60.0,
            5, 60.0,
            6, 30.0
    );

    @Override
    public void run(String... args) {
        // Check schema state
        List<Map<String, Object>> tableInfo = jdbcTemplate.queryForList(
                "PRAGMA table_info(test_results)");
        boolean hasPercentageColumn = tableInfo.stream()
                .anyMatch(row -> "percentage".equals(((String) row.get("name"))));
        boolean hasPointsColumn = tableInfo.stream()
                .anyMatch(row -> "points".equals(((String) row.get("name"))));

        // If points column doesn't exist, nothing to migrate
        if (!hasPointsColumn) {
            log.info("No 'points' column found. Assuming migration already done or empty schema.");
            return;
        }

        // Points exists with data - need to convert
        // Case 1: Hibernate added 'percentage' column, now we copy from points to percentage and drop points
        // Case 2: Only points exists (no Hibernate update), so we rename after conversion
        
        log.info("Found test_results.points column. Starting migration...");

        try {
            // Step 1: Find all results and their corresponding test running numbers
            String sql = """
                    SELECT tr.id, tr.points, t.running_number
                    FROM test_results tr
                    JOIN test_registrations tre ON tr.test_registration_id = tre.id
                    JOIN tests t ON tre.test_id = t.id
                    WHERE tr.points IS NOT NULL
                    """;

            List<Map<String, Object>> rows = jdbcTemplate.queryForList(sql);
            int updated = 0;
            int unconverted = 0;
            int outOfRange = 0;

            for (Map<String, Object> row : rows) {
                Long resultId = ((Number) row.get("id")).longValue();
                Integer points = row.get("points") == null ? null : ((Number) row.get("points")).intValue();
                Integer runningNumber = ((Number) row.get("running_number")).intValue();

                if (points == null) {
                    // Null stays null, no conversion needed
                    continue;
                }

                Double divisor = DIVISORS.get(runningNumber);
                if (divisor == null) {
                    log.warn("Test result id={} for test running_number={} has no known scale. Value {} left unconverted.",
                            resultId, runningNumber, points);
                    unconverted++;
                    continue;
                }

                double percentage = points.doubleValue() / divisor * 100.0;
                
                if (percentage < 0 || percentage > 100) {
                    log.warn("Test result id={} has out-of-range percentage {} (from points {} with divisor {}). Stored as-is for review.",
                            resultId, percentage, points, divisor);
                    outOfRange++;
                }

                // Update the percentage column with converted value
                if (hasPercentageColumn) {
                    // Hibernate created 'percentage' column - write there
                    jdbcTemplate.update(
                            "UPDATE test_results SET percentage = ? WHERE id = ?",
                            percentage, resultId
                    );
                } else {
                    // Only 'points' exists - convert in-place, will rename later
                    jdbcTemplate.update(
                            "UPDATE test_results SET points = CAST(? AS REAL) WHERE id = ?",
                            percentage, resultId
                    );
                }
                updated++;
            }

            log.info("Converted {} result scores to percentage values.", updated);
            if (unconverted > 0) {
                log.warn("{} results left unconverted (unknown test scale).", unconverted);
            }
            if (outOfRange > 0) {
                log.warn("{} results have out-of-range percentage values for manual review.", outOfRange);
            }

            // Step 2: Clean up 'points' column
            if (hasPercentageColumn) {
                // Hibernate created 'percentage', so just drop 'points'
                jdbcTemplate.execute("ALTER TABLE test_results DROP COLUMN points");
                log.info("Dropped old 'points' column.");
            } else {
                // Only 'points' exists, rename it to 'percentage'
                jdbcTemplate.execute("ALTER TABLE test_results RENAME COLUMN points TO percentage");
                log.info("Renamed column 'points' to 'percentage'.");
            }

        } catch (Exception e) {
            log.error("Migration failed: {}", e.getMessage(), e);
            // Don't throw - application should still start if migration fails
        }
    }
}
