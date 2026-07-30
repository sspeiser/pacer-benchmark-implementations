package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import jakarta.annotation.PostConstruct;
import java.util.List;
import java.util.Map;

/**
 * One-time migration: converts existing test-result scores from unscaled points to percentages (0-100).
 * <p>
 * Running numbers 1,2,4,5 were graded out of 60; running numbers 3,6 out of 30.
 * Results with an unknown running number are left unconverted and surfaced as warnings.
 * <p>
 * Safe to run multiple times — only rows where score is null AND points is non-null are processed.
 */
@Component
class TestResultMigrationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigrationRunner.class);

    // runningNumber → divisor (the old "out of X" scale)
    // Tests 1,2,4,5 graded out of 60; tests 3,6 graded out of 30.
    private static final int[] DIVISORS = {0, 60, 60, 30, 60, 60, 30};

    private final JdbcTemplate jdbcTemplate;

    TestResultMigrationRunner(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @PostConstruct
    void migrate() {
        boolean hasScoreColumn = schemaHasColumn("test_results", "score");
        if (!hasScoreColumn) {
            log.info("No score column in test_results — Hibernate will create it on next startup, skipping migration");
            return;
        }

        long testCount = jdbcTemplate.queryForObject("SELECT COUNT(*) FROM tests", Long.class);
        log.info("TestResultMigrationRunner: found {} tests in database", testCount);
        if (testCount == 0) {
            log.info("No tests found — skipping test-result migration");
            return;
        }

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT tr.id, tr.points, t.running_number " +
                        "FROM test_results tr " +
                        "JOIN test_registrations trj ON tr.test_registration_id = trj.id " +
                        "JOIN tests t ON trj.test_id = t.id " +
                        "WHERE tr.points IS NOT NULL AND tr.score IS NULL");

        log.info("TestResultMigrationRunner: fetched {} rows to migrate", rows.size());

        int migrated = 0, skippedNull = 0, warnedUnknownScale = 0;
        for (Map<String, Object> row : rows) {
            Long id = ((Number) row.get("id")).longValue();
            Integer oldPoints = row.get("points") != null ? ((Number) row.get("points")).intValue() : null;
            if (oldPoints == null) { skippedNull++; continue; }

            Integer rn = row.get("running_number") != null
                    ? ((Number) row.get("running_number")).intValue() : null;
            if (rn == null) {
                log.warn("TestResult {} has no associated test — leaving unconverted", id);
                warnedUnknownScale++;
                continue;
            }

            Double divisor = lookupDivisor(rn);
            if (divisor == null) {
                log.warn("TestResult {} → test runningNumber={} has no known scale — leaving unconverted", id, rn);
                warnedUnknownScale++;
                continue;
            }

            double percentage = oldPoints / divisor * 100.0;
            log.info("TestResult {} converting {} / {} * 100 = {}", id, oldPoints, divisor, percentage);
            jdbcTemplate.update("UPDATE test_results SET score = ? WHERE id = ?", Double.toString(percentage), id);
            migrated++;
        }

        log.info("Migration complete: {} migrated, {} skipped (null points), {} warned (unknown scale)",
                migrated, skippedNull, warnedUnknownScale);
    }

    private boolean schemaHasColumn(String table, String column) {
        try {
            Integer count = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM pragma_table_info('" + table + "') WHERE name='" + column + "'", Integer.class);
            return count != null && count > 0;
        } catch (Exception e) {
            log.warn("Could not check schema for {}.{}: {}", table, column, e.getMessage());
            return false;
        }
    }

    static Double lookupDivisor(int runningNumber) {
        if (runningNumber >= 1 && runningNumber < DIVISORS.length) {
            return (double) DIVISORS[runningNumber];
        }
        return null;
    }
}
