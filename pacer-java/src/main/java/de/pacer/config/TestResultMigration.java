package de.pacer.config;

import jakarta.annotation.PostConstruct;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * Migrates test_results from the old "points" schema to the new "score" (percentage) schema.
 * <p>
 * Divisors: tests 1,2,4,5 out of 60; tests 3,6 out of 30.</br>
 * Test number = running_number from the 'tests' table, reached via test_results -&gt;
 * test_registrations -&gt; tests.</br>
 * Null scores stay null (not graded yet).</br>
 * Running numbers outside 1-6 are left unconverted and logged as warnings.</br>
 * Converted values outside [0, 100] are stored as-is (data quality flag) and warned.</br>
 * Idempotent: safe to run multiple times; no-op against an already-migrated database.
 */
@Component
public class TestResultMigration {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigration.class);

    private final JdbcTemplate jdbcTemplate;

    public TestResultMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @PostConstruct
    void migrate() {
        Integer pointCount = jdbcTemplate.queryForObject(
                "SELECT count(*) FROM test_results WHERE points IS NOT NULL", Integer.class);

        if (pointCount == null || pointCount == 0) {
            log.info("Test result migration: nothing to migrate (no points data found).");
            return;
        }

        log.info("Test result migration: converting {} row(s) with points values.", pointCount);
        int warningCount = 0;

        java.util.List<Object[]> rows = jdbcTemplate.query(
                "SELECT tr.id, tr.points, t.running_number " +
                        "FROM test_results tr " +
                        "INNER JOIN test_registrations terg ON tr.test_registration_id = terg.id " +
                        "INNER JOIN tests t ON terg.test_id = t.id " +
                        "WHERE tr.points IS NOT NULL",
                (rs, rowNum) -> new Object[] {
                        rs.getLong("id"),
                        rs.getInt("points"),
                        rs.getInt("running_number")
                });

        for (Object[] row : rows) {
            Long resultId = ((Number) row[0]).longValue();
            Integer points = (Integer) row[1];
            int runningNumber = ((Number) row[2]).intValue();

            double score;

            if (runningNumber >= 1 && runningNumber <= 6) {
                int divisor = getDivisor(runningNumber);
                score = points / (double) divisor * 100.0;
            } else {
                log.warn("Test result id={}, running_number={} has no known scale - skipping conversion for {} points",
                        resultId, runningNumber, points);
                warningCount++;
                continue;
            }

            if (score < 0 || score > 100) {
                log.warn("Test result id={}, running_number={} converts to {}% (outside [0,100]) - data quality issue",
                        resultId, runningNumber, score);
                warningCount++;
            }

            jdbcTemplate.update(
                    "UPDATE test_results SET score = ? WHERE id = ?", score, resultId);
        }

        jdbcTemplate.update("UPDATE test_results SET points = NULL");
        log.info("Test result migration: complete (warnings={}).", warningCount);
    }

    private static int getDivisor(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> -1;
        };
    }
}
