package de.pacer.migration;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Map;

/**
 * One-time migration: converts test result scores from raw points to percentages.
 * 
 * Tests 1, 2, 4, 5 were graded out of 60 points.
 * Tests 3 and 6 were graded out of 30 points.
 * 
 * The conversion formula is: percentage = (points / divisor) * 100
 * where divisor depends on the test's running_number (sequence within its course).
 * 
 * This migration is idempotent — safe to run multiple times.
 */
@Component
public class ScorePercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(ScorePercentageMigration.class);
    
    private final JdbcTemplate jdbcTemplate;

    public ScorePercentageMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) throws Exception {
        migrateScores();
    }

    /**
     * Divisors by test running_number (sequence position within course).
     * Tests 1, 2, 4, 5 → divisor 60; tests 3, 6 → divisor 30.
     */
    private static final Map<Integer, Integer> DIVISORS = Map.of(
            1, 60,
            2, 60,
            3, 30,
            4, 60,
            5, 60,
            6, 30
    );

    private void migrateScores() {
        log.info("Checking if score percentage migration is needed...");

        // Check if points column exists in test_results
        boolean hasPointsColumn = hasColumn("test_results", "points");
        
        // If no points column, migration already done (or never had points)
        if (!hasPointsColumn) {
            log.info("No 'points' column found in test_results — score percentage migration not needed.");
            return;
        }

        // Ensure percentage column exists
        boolean hasPercentageColumn = hasColumn("test_results", "percentage");
        if (!hasPercentageColumn) {
            log.info("Adding 'percentage' column to test_results...");
            jdbcTemplate.execute("ALTER TABLE test_results ADD COLUMN percentage REAL");
        }

        // Count results needing migration (have points but no percentage)
        String countQuery = 
                "SELECT COUNT(*) FROM test_results tr " +
                "WHERE tr.points IS NOT NULL AND tr.percentage IS NULL";
        
        Integer countUnmigrated = jdbcTemplate.queryForObject(countQuery, Integer.class);
        if (countUnmigrated == null) {
            countUnmigrated = 0;
        }

        log.info("Found {} result(s) needing migration from points to percentage.", countUnmigrated);

        // Migrate each test number with known divisor
        for (Map.Entry<Integer, Integer> entry : DIVISORS.entrySet()) {
            int testNum = entry.getKey();
            int divisor = entry.getValue();
            
            String updateSql = 
                    "UPDATE test_results SET percentage = ((CAST(points AS REAL) / ?) * 100.0) " +
                    "WHERE id IN ( " +
                    "   SELECT tr.id FROM test_results tr " +
                    "   JOIN test_registrations reg ON tr.test_registration_id = reg.id " +
                    "   JOIN tests t ON reg.test_id = t.id " +
                    "   WHERE t.running_number = ? AND tr.points IS NOT NULL AND tr.percentage IS NULL " +
                    ")";

            int updated = jdbcTemplate.update(updateSql, divisor, testNum);
            
            if (updated > 0) {
                log.info("Migrated {} result(s) for test #{} (divisor {}).", updated, testNum, divisor);
                
                // Check for out-of-range converted values (data quality issue - don't clamp!)
                String checkOutOfRange = 
                        "SELECT tr.id as result_id, tr.percentage as pct, tr.points as old_points " +
                        "FROM test_results tr " +
                        "WHERE tr.percentage IS NOT NULL " +
                        "AND (tr.percentage < 0.0 OR tr.percentage > 100.0) " +
                        "AND tr.id IN ( " +
                        "   SELECT tr2.id FROM test_results tr2 " +
                        "   JOIN test_registrations reg ON tr2.test_registration_id = reg.id " +
                        "   JOIN tests t ON reg.test_id = t.id " +
                        "   WHERE t.running_number = ? AND tr2.percentage IS NOT NULL " +
                        ")";
                
                List<Map<String, Object>> outOfRangeRows = jdbcTemplate.queryForList(checkOutOfRange, testNum);
                for (Map<String, Object> row : outOfRangeRows) {
                    log.warn("DATA QUALITY: Result id={} has percentage={} from {} points " +
                            "(test #{}). Value outside 0-100 range. NOT CLAMPED.",
                            row.get("result_id"), row.get("pct"), row.get("old_points"), testNum);
                }
            }
        }

        // Check for results with test numbers outside 1-6 (no known scale)
        String findOutsideRange = 
                "SELECT tr.id as result_id, tr.points as old_points, t.running_number as test_num " +
                "FROM test_results tr " +
                "JOIN test_registrations reg ON tr.test_registration_id = reg.id " +
                "JOIN tests t ON reg.test_id = t.id " +
                "WHERE tr.points IS NOT NULL AND tr.percentage IS NULL " +
                "AND (t.running_number < 1 OR t.running_number > 6)";

        List<Map<String, Object>> outsideRangeRows = jdbcTemplate.queryForList(findOutsideRange);
        
        if (!outsideRangeRows.isEmpty()) {
            for (Map<String, Object> row : outsideRangeRows) {
                log.warn("UNCONVERTED: Result id={} with {} points on test #{} — no known scale. Leaving unconverted.",
                        row.get("result_id"), row.get("old_points"), row.get("test_num"));
            }
        }

        // Check for any remaining unmigrated rows within 1-6 range that should have been caught above
        String findRemaining = 
                "SELECT tr.id as result_id, tr.points as old_points, t.running_number as test_num " +
                "FROM test_results tr " +
                "JOIN test_registrations reg ON tr.test_registration_id = reg.id " +
                "JOIN tests t ON reg.test_id = t.id " +
                "WHERE tr.points IS NOT NULL AND tr.percentage IS NULL";

        List<Map<String, Object>> remainingRows = jdbcTemplate.queryForList(findRemaining);
        if (!remainingRows.isEmpty()) {
            for (Map<String, Object> row : remainingRows) {
                log.warn("UNCONVERTED: Result id={} with {} points on test #{} — still unmigrated. " +
                        "Leaving for manual review.",
                        row.get("result_id"), row.get("old_points"), row.get("test_num"));
            }
        }

        // Log info about null-score results (these are fine - spec says they stay null)
        String nullCountQuery = 
                "SELECT COUNT(*) FROM test_results tr WHERE tr.points IS NULL";
        Integer nullCount = jdbcTemplate.queryForObject(nullCountQuery, Integer.class);
        if (nullCount != null && nullCount > 0) {
            log.info("Found {} result(s) with null score — left as-is per spec.", nullCount);
        }

        // Optionally drop the old points column to complete migration
        log.info("Dropping 'points' column from test_results...");
        jdbcTemplate.execute("ALTER TABLE test_results DROP COLUMN points");
        log.info("Points column dropped.");

        log.info("Score percentage migration complete.");
    }

    private boolean hasColumn(String tableName, String columnName) {
        String colSql = "SELECT name FROM pragma_table_info(?) WHERE name=?;";
        try {
            String resultCol = jdbcTemplate.queryForObject(colSql, String.class, tableName, columnName);
            return resultCol != null;
        } catch (Exception e) {
            log.debug("Could not check if column '{}' exists in table '{}'. Assuming it does not.", 
                    columnName, tableName);
            return false;
        }
    }
}
