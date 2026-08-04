package de.pacer.config;

import de.pacer.repository.TestResultRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/**
 * One-time migration: converts legacy {@code points} values to percentages based on each test's
 * own scale. Test numbers 1,2,4,5 have divisor 60; test numbers 3 and 6 have divisor 30.
 * Results whose test number falls outside 1-6 are left unconverted with a warning.
 * Idempotent: safe to run multiple times (skips already-converted rows).
 */
@Component
public class PointsToPercentageMigrationRunner implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(PointsToPercentageMigrationRunner.class);

    private final TestResultRepository testResultRepository;
    private final JdbcTemplate jdbcTemplate;

    public PointsToPercentageMigrationRunner(TestResultRepository testResultRepository,
                                             JdbcTemplate jdbcTemplate) {
        this.testResultRepository = testResultRepository;
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) throws Exception {
        migratePointsToPercentages();
    }

    /**
     * Returns the point-scale divisor for a given test running number.
     */
    private static int getDivisorForTestNumber(int runningNumber) {
        return switch (runningNumber) {
            case 3, 6 -> 30;
            case 1, 2, 4, 5 -> 60;
            default -> -1; // unknown scale
        };
    }

    private void migratePointsToPercentages() {
        // Ensure the percent_score column exists (Hibernate ddl-auto=update is usually fine,
        // but this guards against edge cases with SQLite ALTER TABLE).
        ensurePercentScoreColumnExists();

        var rows = testResultRepository.findResultsNeedMigration();

        if (rows.isEmpty()) {
            log.info("PointsToPercentage migration: nothing to convert.");
            return;
        }

        int converted = 0;
        int warned = 0;

        for (Object[] row : rows) {
            Long resultId = ((Number) row[0]).longValue();
            Integer points = ((Number) row[1]).intValue();
            Integer runningNumber = ((Number) row[2]).intValue();

            int divisor = getDivisorForTestNumber(runningNumber);
            if (divisor <= 0) {
                // Test number outside known range — leave unconverted, warn.
                log.warn("PointsToPercentage migration: result {} has test running_number={} with no "
                        + "known scale (points={}). Skipping conversion — manual review required.",
                        resultId, runningNumber, points);
                warned++;
                continue;
            }

            double percent = points / (double) divisor * 100.0;

            // Check if the resulting percentage is outside 0-100 — this indicates data quality
            // issues. Do NOT clamp; store as-is and warn so the problem is visible.
            if (percent < 0 || percent > 100) {
                log.warn("PointsToPercentage migration: result {} converts to {:.2f}% from {} points "
                        + "(divisor={}), which is outside 0-100. Storing raw converted value — data "
                        + "quality issue requires review.", resultId, percent, points, divisor);
                warned++;
            }

            testResultRepository.updatePercentScore(resultId, percent);
            converted++;
        }

        log.info("PointsToPercentage migration complete: {} rows converted, {} rows warned.", converted, warned);
    }

    /**
     * Ensures the percent_score column exists in the test_results table.
     * Guards against edge cases where Hibernate ddl-update might be behind for SQLite.
     */
    private void ensurePercentScoreColumnExists() {
        try {
            // Try to add the column — will no-op or fail gracefully if it already exists.
            jdbcTemplate.execute("ALTER TABLE test_results ADD COLUMN percent_score REAL");
            log.info("PointsToPercentage migration: added percent_score column to test_results.");
        } catch (Exception e) {
            // Column likely already exists (e.g. "duplicate column name" on SQLite).
            // In that case, we can proceed — the existing column is what we want.
            if (!e.getMessage().contains("duplicate") && !e.getMessage().contains("already")) {
                log.warn("PointsToPercentage migration: unexpected issue ensuring percent_score column: {}", e.getMessage());
            }
        }
    }
}
