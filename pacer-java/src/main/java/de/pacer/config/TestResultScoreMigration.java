package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/**
 * One-time migration from raw test-result points to percentage (0-100).
 *
 * Divisors per test running-number: 1,2,4,5 → 60 ; 3,6 → 30.
 * Idempotent – safe against already-migrated databases or empty tables.
 */
@Component
public class TestResultScoreMigration {

    private static final Logger LOG = LoggerFactory.getLogger(TestResultScoreMigration.class);

    private final JdbcTemplate jdbc;

    public TestResultScoreMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @EventListener(ApplicationReadyEvent.class)
    @Transactional
    public void migrate() {
        LOG.info("Running test-result score migration (points → percentage)...");

        // Check whether the legacy points column still exists.
        Integer hasPointsCol = jdbc.queryForObject(
                "SELECT count(*) FROM pragma_table_info('test_results') WHERE name='points'",
                Integer.class);
        if (hasPointsCol == null || hasPointsCol == 0) {
            LOG.info("No 'points' column – migration not needed.");
            return;
        }

        // Check whether the target percentage column already exists; add it if missing.
        Integer hasPercentCol = jdbc.queryForObject(
                "SELECT count(*) FROM pragma_table_info('test_results') WHERE name='percentage'",
                Integer.class);
        if (hasPercentCol == null || hasPercentCol == 0) {
            LOG.info("Adding 'percentage' column.");
            // SQLite supports nullable additions freely. We use REAL for fractional %, and
            // a default of NULL so existing rows stay unconverted until our UPDATE below.
            jdbc.execute("ALTER TABLE test_results ADD COLUMN percentage REAL");
        }

        // Migrate only rows that have points AND whose percentage is still NULL (idempotency).
        migrateRows();
    }

    private void migrateRows() {
        int migrated = 0;
        int skippedUnknownScale = 0;
        int skippedOutOfRange = 0;

        // Fetch all unconverted rows: points IS NOT NULL AND percentage IS NULL.
        var rows = jdbc.queryForList(
                "SELECT tr.id AS trId, t.running_number AS rn " +
                        "FROM test_results tr " +
                        "JOIN test_registrations reg ON tr.test_registration_id = reg.id " +
                        "JOIN tests t ON reg.test_id = t.id " +
                        "WHERE tr.points IS NOT NULL AND tr.percentage IS NULL");

        for (var row : rows) {
            Long trId;
            Integer rn;
            try {
                trId = ((Number) row.get("trId")).longValue();
                rn = ((Number) row.get("rn")).intValue();
            } catch (Exception e) {
                LOG.warn("Could not parse migration row: {}", row);
                continue;
            }

            // Divisor lookup – known scales only.
            Integer divisor = getDivisor(rn);
            if (divisor == null) {
                skippedUnknownScale++;
                LOG.warn("[ScoreMigration] Test result id={} on test running_number={} has no known scale – leaving unconverted for manual review.", trId, rn);
                continue;
            }

            // Read the raw points value and apply formula: percentage = points / divisor * 100
            Integer points;
            try {
                points = ((Number) jdbc.queryForObject(
                        "SELECT points FROM test_results WHERE id = ?",
                        Integer.class, trId)).intValue();
            } catch (Exception e) {
                LOG.warn("Could not read points for result id={}", trId);
                continue;
            }

            double percentage = (double) points / divisor * 100.0;

            // Do NOT clamp – store the computed value even if out of range so the anomaly is visible.
            jdbc.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, trId);
            migrated++;

            if (percentage < 0 || percentage > 100) {
                skippedOutOfRange++;
                LOG.warn("[ScoreMigration] Test result id={} points={} divisor={} → percentage={}% is outside 0-100. Stored as-is for review.",
                        trId, points, divisor, percentage);
            }
        }

        LOG.info("Score migration done: {} converted, {} unknown scale (skipped), {} out-of-range values flagged.",
                migrated, skippedUnknownScale, skippedOutOfRange);
    }

    /** Return the divisor for a given test running-number, or null if the test number is not in 1-6. */
    private Integer getDivisor(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6      -> 30;
            default         -> null;
        };
    }
}
