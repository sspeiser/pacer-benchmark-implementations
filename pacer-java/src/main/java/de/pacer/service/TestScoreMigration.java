package de.pacer.service;

import org.springframework.boot.CommandLineRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.logging.Logger;

/**
 * One-time migration from raw "points" column to "percentage" (0-100) in test_results.
 *
 * Divisor per test running-number:
 *   Tests 1,2,4,5 → 60; Tests 3,6 → 30.
 *
 * The migration is idempotent — it only runs when the legacy "points" column still exists.
 */
@Component
public class TestScoreMigration implements CommandLineRunner {

    private static final Logger log = Logger.getLogger(TestScoreMigration.class.getName());

    /** Divisor for each test running_number (1-based; index 0 is unused). */
    static int divisorForRunningNumber(int rn) {
        return switch (rn) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6       -> 30;
            default         -> -1; // unknown — should not be converted
        };
    }

    private final JdbcTemplate jdbc;

    public TestScoreMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(String... args) {
        /* ── Step 1: Check whether the old "points" column still exists ── */
        Integer pointsColumnCount = jdbc.queryForObject(
                "SELECT count(*) FROM pragma_table_info('test_results') WHERE name='points'",
                Integer.class);

        if (pointsColumnCount == null || pointsColumnCount == 0) {
            // Nothing to do — either already migrated or fresh schema.
            return;
        }

        log.info("TestScoreMigration: legacy 'points' column detected — starting migration.");

        /* ── Step 2: Fetch all rows that need conversion ── */
        var rows = jdbc.queryForList(
                "SELECT tr.id AS result_id, tr.points,"
                        + " t.running_number"
                        + " FROM test_results tr"
                        + " JOIN test_registrations reg ON tr.test_registration_id = reg.id"
                        + " JOIN tests t ON reg.test_id = t.id"
                        + " WHERE tr.points IS NOT NULL");

        int converted = 0;
        int skipped   = 0;

        for (var row : rows) {
            long resultId    = ((Number) row.get("result_id")).longValue();
            double points    = ((Number) row.get("points")).doubleValue();
            int runningNum   = ((Number) row.get("running_number")).intValue();
            int divisor      = divisorForRunningNumber(runningNum);

            if (divisor < 0) {
                // Unknown scale — leave unconverted and flag.
                log.warning("TestScoreMigration: skipped result id=" + resultId
                        + ", running_number=" + runningNum
                        + ", points=" + (int) points
                        + " — no known divisor");
                skipped++;
                continue;
            }

            double percentage = (points / divisor) * 100.0;
            jdbc.update("UPDATE test_results SET percentage = ? WHERE id = ?",
                    percentage, resultId);
            converted++;

            if (percentage < 0 || percentage > 100) {
                log.warning("TestScoreMigration: result id=" + resultId
                        + " converted to " + percentage + "% — outside 0-100 range (data-quality issue)");
            }
        }

        /* ── Step 3: Drop the obsolete column ── */
        jdbc.execute("ALTER TABLE test_results DROP COLUMN points");
        log.info("TestScoreMigration: converted " + converted + " row(s), skipped " + skipped + " row(s), dropped legacy column.");
    }
}
