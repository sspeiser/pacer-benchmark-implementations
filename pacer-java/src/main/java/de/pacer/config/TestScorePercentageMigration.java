package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * One-time migration: converts historical test-result scores stored as raw
 * "points" into percentages (0-100). The scale for a result is determined by
 * its test's position within the course (running_number): tests 1, 2, 4 and 5
 * were graded out of 60 points; tests 3 and 6 out of 30.
 *
 * <p>Runs automatically on application startup. It is safe against a database
 * that already holds test results in the old shape (the normal case), safe
 * against a fresh database, and idempotent: once the old {@code points} column
 * has been migrated it is dropped, so a later startup finds nothing to migrate
 * and does nothing.
 *
 * <p>Results whose test number has no known scale are left unconverted (the raw
 * value is preserved) and are logged for manual review. Results that convert to
 * a value outside 0-100 are stored as computed — never clamped — and logged too.
 */
@Component
public class TestScorePercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestScorePercentageMigration.class);

    /** Test running number -> points scale that test was graded out of. */
    private static final Map<Integer, Integer> SCALES = new LinkedHashMap<>();
    static {
        SCALES.put(1, 60);
        SCALES.put(2, 60);
        SCALES.put(3, 30);
        SCALES.put(4, 60);
        SCALES.put(5, 60);
        SCALES.put(6, 30);
    }

    private final JdbcTemplate jdbcTemplate;

    public TestScorePercentageMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(ApplicationArguments args) {
        migrate();
    }

    public void migrate() {
        if (!hasColumn("test_results", "points")) {
            log.info("Test-score migration: no 'points' column present, nothing to migrate.");
            return;
        }

        log.warn("Test-score migration: converting historical 'points' to percentages (0-100).");

        if (!hasColumn("test_results", "percentage")) {
            jdbcTemplate.execute("ALTER TABLE test_results ADD COLUMN percentage REAL");
        }

        // Every scored result, joined to the position of its test within the course.
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT tr.id AS result_id, t.running_number AS test_number, tr.points AS points " +
                "FROM test_results tr " +
                "JOIN test_registrations reg ON tr.test_registration_id = reg.id " +
                "JOIN tests t ON reg.test_id = t.id " +
                "WHERE tr.points IS NOT NULL");

        int converted = 0;
        int preserved = 0;
        for (Map<String, Object> row : rows) {
            long resultId = ((Number) row.get("result_id")).longValue();
            int testNumber = ((Number) row.get("test_number")).intValue();
            int points = ((Number) row.get("points")).intValue();

            Integer scale = SCALES.get(testNumber);
            if (scale == null) {
                // No known scale for this test number: keep the raw value rather
                // than guessing, and surface it for manual review.
                jdbcTemplate.update("UPDATE test_results SET percentage = ? WHERE id = ?", points, resultId);
                preserved++;
                log.warn("Test-score migration: result id={} belongs to test #{}, which has no known " +
                        "scale; left unconverted as {} for manual review.", resultId, testNumber, points);
                continue;
            }

            double percentage = points * 100.0 / scale;
            jdbcTemplate.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, resultId);
            converted++;
            if (percentage < 0 || percentage > 100) {
                log.warn("Test-score migration: result id={} converts to {}%, which is outside 0-100; " +
                        "stored as-is (not clamped) for manual review.", resultId, percentage);
            }
        }

        // The old column is no longer used and would otherwise cause a later run
        // of this migration to re-scale already-converted rows.
        jdbcTemplate.execute("ALTER TABLE test_results DROP COLUMN points");

        log.warn("Test-score migration: converted {} result(s) to percentages, preserved {} result(s) " +
                "with no known scale; dropped the old 'points' column.", converted, preserved);
    }

    private boolean hasColumn(String table, String column) {
        List<Map<String, Object>> cols = jdbcTemplate.queryForList("PRAGMA table_info(" + table + ")");
        for (Map<String, Object> col : cols) {
            if (column.equalsIgnoreCase(String.valueOf(col.get("name")))) {
                return true;
            }
        }
        return false;
    }
}
