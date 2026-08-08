package de.pacer.config;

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
 * One-time historical migration: test results used to store an unscaled integer
 * ("points") whose scale depended on the test's position within its course
 * (tests 1, 2, 4 and 5 were out of 60; tests 3 and 6 out of 30). Scores are now
 * stored directly as a percentage in 0-100.
 *
 * Every existing result's points value is converted by dividing by its test's
 * scale and multiplying by 100. Results with no score stay null. Results whose
 * test number has no known scale, or that convert to a value outside 0-100, are
 * surfaced via a warning (naming the affected rows) and stored/converted as-is —
 * never clamped.
 *
 * Runs automatically on application startup, and is safe against a database that
 * already holds results in the old shape (the normal case). It is idempotent:
 * the legacy "points" column only exists before the first run, and conversion is
 * only ever performed once.
 */
@Component
public class PointsToPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(PointsToPercentageMigration.class);

    private final JdbcTemplate jdbcTemplate;

    public PointsToPercentageMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        List<String> columns = jdbcTemplate.query(
                "PRAGMA table_info(test_results)",
                (rs, rowNum) -> rs.getString("name").toLowerCase());
        boolean hasPoints = columns.contains("points");
        boolean hasPercentage = columns.contains("percentage");

        if (!hasPoints) {
            log.info("PointsToPercentageMigration: no legacy 'points' column — nothing to migrate.");
            return;
        }
        if (!hasPercentage) {
            jdbcTemplate.execute("ALTER TABLE test_results ADD COLUMN percentage DOUBLE");
        }

        // If any percentage values already exist while the legacy column is still
        // present, the conversion has already run once — do not run it again.
        Integer alreadyConverted = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM test_results WHERE percentage IS NOT NULL", Integer.class);
        if (alreadyConverted != null && alreadyConverted > 0) {
            log.info("PointsToPercentageMigration: {} row(s) already converted — skipping conversion.", alreadyConverted);
        } else {
            convertLegacyPoints();
        }

        jdbcTemplate.execute("ALTER TABLE test_results DROP COLUMN points");
        log.info("PointsToPercentageMigration: completed.");
    }

    private void convertLegacyPoints() {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT id, test_registration_id, points FROM test_results WHERE points IS NOT NULL");
        int converted = 0;
        for (Map<String, Object> row : rows) {
            long id = ((Number) row.get("id")).longValue();
            long registrationId = ((Number) row.get("test_registration_id")).longValue();
            int points = ((Number) row.get("points")).intValue();

            Integer testNumber = jdbcTemplate.query(
                    "SELECT t.running_number FROM test_registrations tr JOIN tests t ON t.id = tr.test_id WHERE tr.id = ?",
                    rs -> rs.next() ? rs.getInt(1) : null,
                    registrationId);

            if (testNumber == null) {
                log.warn("PointsToPercentageMigration: test result id={} (registration id={}) has no test; " +
                        "left unconverted (points={}).", id, registrationId, points);
                continue;
            }
            Integer divisor = divisorForTestNumber(testNumber);
            if (divisor == null) {
                log.warn("PointsToPercentageMigration: test result id={} (registration id={}) belongs to test number {} " +
                        "which has no known scale; left unconverted (points={}).", id, registrationId, testNumber, points);
                continue;
            }

            double percentage = (double) points / divisor * 100.0;
            if (percentage < 0 || percentage > 100) {
                log.warn("PointsToPercentageMigration: test result id={} (registration id={}) converts to {}% which is " +
                        "outside 0-100; storing as-is (not clamped): points={} on test number {} (divisor {}).",
                        id, registrationId, percentage, points, testNumber, divisor);
            }
            jdbcTemplate.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, id);
            converted++;
        }
        log.info("PointsToPercentageMigration: converted {} result(s) from points to percentage.", converted);
    }

    private Integer divisorForTestNumber(int testNumber) {
        return switch (testNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }
}
