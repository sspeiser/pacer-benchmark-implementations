package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

/**
 * One-time migration: converts test result points to percentages.
 * 
 * Tests 1,2,4,5 have divisor 60; tests 3,6 have divisor 30.
 * Results from tests outside 1-6 are left unconverted and logged as warnings.
 * Idempotent — safe to run repeatedly.
 */
@Service
public class TestResultMigrationService {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigrationService.class);

    private final JdbcTemplate jdbcTemplate;

    public TestResultMigrationService(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /**
     * Run the points→percentage migration if needed.
     */
    public void migratePointsToPercentage() {
        // Check if there's anything to convert: rows with non-null points that haven't been converted yet
        long unconvertedCount = jdbcTemplate.queryForObject(
                """
                SELECT COUNT(*) FROM test_results tre
                  JOIN test_registrations tr ON tre.test_registration_id = tr.id
                  JOIN tests t ON tr.test_id = t.id
                 WHERE tre.points IS NOT NULL
                   AND (tre.percentage IS NULL OR tre.points * 100.0 / 
                        CASE t.running_number
                          WHEN 1 THEN 60 WHEN 2 THEN 60
                          WHEN 3 THEN 30 WHEN 4 THEN 60
                          WHEN 5 THEN 60 WHEN 6 THEN 30
                          ELSE 1 END != tre.percentage)
                   AND t.running_number IN (1,2,3,4,5,6)
                """,
                Long.class);

        if (unconvertedCount == 0) {
            log.info("Points→percentage migration: nothing to convert.");
            return;
        }

        log.info("Points→percentage migration: {} rows need conversion.", unconvertedCount);

        // Convert points → percentage using the correct divisor per test running_number.
        String conversionSql = """
                UPDATE test_results
                   SET percentage = (
                       CASE t.running_number
                         WHEN 1 THEN points * 100.0 / 60
                         WHEN 2 THEN points * 100.0 / 60
                         WHEN 3 THEN points * 100.0 / 30
                         WHEN 4 THEN points * 100.0 / 60
                         WHEN 5 THEN points * 100.0 / 60
                         WHEN 6 THEN points * 100.0 / 30
                         ELSE NULL
                       END
                   )
                  FROM test_registrations tr
                 JOIN tests t ON tr.test_id = t.id
                 WHERE tr.id = test_results.test_registration_id
                   AND points IS NOT NULL
                   AND t.running_number IN (1,2,3,4,5,6)
                """;

        int rowsAffected = jdbcTemplate.update(conversionSql);
        log.info("Points→percentage migration: {} rows converted.", rowsAffected);

        // Log results with unknown test numbers that were NOT converted
        String findOutOfRangeSql = """
                SELECT tre.id AS result_id, tre.points, t.running_number
                  FROM test_results tre
                 JOIN test_registrations tr ON tre.test_registration_id = tr.id
                 JOIN tests t ON tr.test_id = t.id
                 WHERE tre.points IS NOT NULL
                   AND t.running_number NOT IN (1, 2, 3, 4, 5, 6)
                """;

        var unconvertedRows = jdbcTemplate.query(
                findOutOfRangeSql,
                (rs, rowNum) -> String.format("test_result id=%d points=%s running_number=%d",
                        rs.getInt(1), rs.getString(2), rs.getInt(3)));
        for (String row : unconvertedRows) {
            log.warn("Unconverted result (unknown test number): {}", row);
        }

        // Log results that produce percentages outside 0-100 (data quality issue — do NOT clamp)
        String findOutOfBoundsSql = """
                SELECT tre.id AS result_id, tre.percentage, t.running_number
                  FROM test_results tre
                 JOIN test_registrations tr ON tre.test_registration_id = tr.id
                 JOIN tests t ON tr.test_id = t.id
                 WHERE tre.percentage IS NOT NULL
                   AND (tre.percentage < 0 OR tre.percentage > 100)
                """;

        var outOfBoundsRows = jdbcTemplate.query(
                findOutOfBoundsSql,
                (rs, rowNum) -> String.format("test_result id=%d percentage=%.2f running_number=%d",
                        rs.getInt(1), rs.getDouble(2), rs.getInt(3)));
        for (String row : outOfBoundsRows) {
            log.warn("Out-of-range percentage (data quality issue): {}", row);
        }

        log.info("Points→percentage migration complete.");
    }
}
