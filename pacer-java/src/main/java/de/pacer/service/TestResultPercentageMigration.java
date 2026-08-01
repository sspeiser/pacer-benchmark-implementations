package de.pacer.service;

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
 * One-time historical migration of test-result scores from unscaled "points" to
 * percentages.
 *
 * <p>Before this change, scores were recorded as a bare integer with no stored
 * notion of scale. The scale was tribal knowledge: tests 1, 2, 4 and 5 were
 * graded out of 60 points; tests 3 and 6 out of 30. This migration rewrites
 * every existing {@code points} value to {@code percentage} using
 * {@code points / divisor * 100}, keyed on the test's position within its
 * course (its {@code running_number}).</p>
 *
 * <p>Rows with no score stay null. Rows whose test number is outside 1-6 have
 * no known scale and are left unconverted, and rows whose converted value falls
 * outside 0-100 are stored as-is (never clamped) — both cases are surfaced in
 * the logs for manual review.</p>
 *
 * <p>The migration is idempotent: it only converts rows whose {@code percentage}
 * is still null, so re-running (e.g. on the next application startup) is a
 * no-op. It is also safe against a database that already holds test results in
 * the old shape — that is the normal case it is built for. If the legacy
 * {@code points} column is absent (a freshly-created database), there is nothing
 * to convert and the migration exits immediately.</p>
 */
@Component
public class TestResultPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultPercentageMigration.class);

    /** Divisor per test number (1-6): tests 1,2,4,5 were out of 60; 3 and 6 out of 30. */
    private static final int[] DIVISOR_BY_TEST_NUMBER = {60, 60, 30, 60, 60, 30};

    private final JdbcTemplate jdbcTemplate;

    public TestResultPercentageMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        if (!legacyPointsColumnExists()) {
            log.info("test_results has no legacy 'points' column — nothing to migrate.");
            return;
        }

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT r.id AS result_id, r.points AS points, t.running_number AS running_number " +
                "FROM test_results r " +
                "JOIN test_registrations tr ON r.test_registration_id = tr.id " +
                "JOIN tests t ON tr.test_id = t.id " +
                "WHERE r.percentage IS NULL AND r.points IS NOT NULL");

        if (rows.isEmpty()) {
            log.info("No legacy test-result points to convert — migration is a no-op.");
            return;
        }

        int converted = 0;
        int skipped = 0;
        for (Map<String, Object> row : rows) {
            long resultId = ((Number) row.get("result_id")).longValue();
            int points = ((Number) row.get("points")).intValue();
            int runningNumber = ((Number) row.get("running_number")).intValue();

            if (runningNumber < 1 || runningNumber > DIVISOR_BY_TEST_NUMBER.length) {
                log.warn("Test result {} has test number {} which has no known scale; " +
                        "leaving its score unconverted for manual review.", resultId, runningNumber);
                skipped++;
                continue;
            }

            int divisor = DIVISOR_BY_TEST_NUMBER[runningNumber - 1];
            double percentage = (double) points / divisor * 100.0;
            if (percentage < 0 || percentage > 100) {
                log.warn("Test result {} converts to {}% which is outside 0-100; " +
                        "storing as-is (not clamped) for manual review.", resultId, percentage);
            }

            jdbcTemplate.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, resultId);
            converted++;
        }

        log.info("Migrated {} test-result score(s) from points to percentage; " +
                "left {} unconverted.", converted, skipped);
    }

    private boolean legacyPointsColumnExists() {
        List<Map<String, Object>> columns = jdbcTemplate.queryForList("PRAGMA table_info(test_results)");
        return columns.stream().anyMatch(col -> "points".equals(col.get("name")));
    }
}
