package de.pacer.config;

import de.pacer.domain.TestResult;
import de.pacer.repository.TestResultRepository;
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
 * One-time historical migration: converts legacy unscaled test-result "points"
 * into a 0-100 percentage, divided by the scale of the test's position within
 * its course (tests 1, 2, 4, 5 were out of 60; tests 3 and 6 out of 30).
 *
 * <p>Runs automatically on application startup, right after Hibernate has made
 * sure the {@code percentage} and {@code points_migrated} columns exist. It is
 * idempotent: rows already marked as migrated are skipped, and the conversion
 * always reads from the immutable legacy {@code points} column, so re-running
 * it produces the same values every time.</p>
 *
 * <p>Rows with no recorded score stay null. Rows whose test number is outside
 * 1-6 (no known scale) are left unconverted, and rows whose converted value
 * falls outside 0-100 are stored as computed (never clamped) — both are
 * surfaced via a warning naming the affected rows for manual review.</p>
 */
@Component
public class TestResultPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultPercentageMigration.class);

    // Scale (divisor) per test running number within its course.
    private static final Map<Integer, Integer> DIVISORS = Map.of(
            1, 60, 2, 60, 3, 30, 4, 60, 5, 60, 6, 30
    );

    private final JdbcTemplate jdbcTemplate;
    private final TestResultRepository testResultRepository;

    public TestResultPercentageMigration(JdbcTemplate jdbcTemplate,
                                         TestResultRepository testResultRepository) {
        this.jdbcTemplate = jdbcTemplate;
        this.testResultRepository = testResultRepository;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        if (!hasLegacyPointsColumn()) {
            // Fresh database created by the new entity shape: no legacy points to convert.
            return;
        }

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT id, points FROM test_results WHERE points IS NOT NULL");
        if (rows.isEmpty()) {
            return;
        }

        int converted = 0;
        int outOfRange = 0;
        int skipped = 0;
        for (Map<String, Object> row : rows) {
            Long id = ((Number) row.get("id")).longValue();
            int points = ((Number) row.get("points")).intValue();

            TestResult result = testResultRepository.findById(id).orElse(null);
            if (result == null) {
                continue;
            }
            // Idempotency: rows converted by a previous run are left alone.
            if (Boolean.TRUE.equals(result.getPointsMigrated())) {
                continue;
            }

            int testNumber = result.getTestRegistration().getTest().getRunningNumber();
            Integer divisor = DIVISORS.get(testNumber);
            if (divisor == null) {
                log.warn("TEST RESULT PERCENTAGE MIGRATION: test result id={} belongs to test number {} "
                        + "(outside 1-6) which has no known scale; left unconverted for manual review.",
                        id, testNumber);
                skipped++;
                continue;
            }

            double percentage = points * 100.0 / divisor;
            result.setPercentage(percentage);
            result.setPointsMigrated(true);
            testResultRepository.save(result);
            converted++;

            if (percentage < 0 || percentage > 100) {
                log.warn("TEST RESULT PERCENTAGE MIGRATION: test result id={} ({} points on test number {}) "
                        + "converts to {}% which is outside 0-100; value was stored unclamped for manual review.",
                        id, points, testNumber, percentage);
                outOfRange++;
            }
        }

        log.info("TEST RESULT PERCENTAGE MIGRATION: converted {} result(s) from points to percentage "
                + "({} outside 0-100 flagged, {} left unconverted).", converted, outOfRange, skipped);
    }

    private boolean hasLegacyPointsColumn() {
        List<Map<String, Object>> columns = jdbcTemplate.queryForList(
                "SELECT name FROM pragma_table_info('test_results') WHERE name = 'points'");
        return !columns.isEmpty();
    }
}
