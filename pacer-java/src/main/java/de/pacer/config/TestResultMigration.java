package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/**
 * One-time migration: convert test_results.points (raw integer) to test_results.percentage (0–100 double).
 * Uses the divisor table derived from each test's running_number (sequential position within its course):
 *   tests 1,2,4,5 → divisor 60 ; tests 3,6 → divisor 30
 * Tests outside 1-6 and out-of-range results are surfaced as warnings; values are NOT clamped.
 */
@Component
public class TestResultMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigration.class);

    // Migration flag table – prevents re-running conversion on subsequent startups.
    private static final String MIGRATION_NAME = "points_to_percentage";

    private final JdbcTemplate jdbcTemplate;

    TestResultMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) throws Exception {
        // Already migrated? Skip.
        if (isMigrationApplied()) {
            log.info("test_results points→percentage migration already applied.");
            return;
        }

        // Check whether the old "points" column even exists.
        boolean hasPoints = jdbcTemplate.queryForObject(
                """
                        SELECT COUNT(*) FROM pragma_table_info('test_results')
                        WHERE name = 'points'
                        """, Integer.class) > 0;

        if (!hasPoints) {
            markApplied();
            log.info("test_results: no legacy 'points' column found – nothing to migrate.");
            return;
        }

        // Convert every row whose points IS NOT NULL and percentage IS NULL.
        int converted = jdbcTemplate.update("""
                        UPDATE test_results SET percentage = (
                            SELECT CASE t.running_number
                                WHEN 1 THEN test_results.points * 100.0 / 60
                               -- WHEN 2 → same divisor as 1
                                WHEN 2 THEN test_results.points * 100.0 / 60
                               -- WHEN 3 → divisor 30
                                WHEN 3 THEN test_results.points * 100.0 / 30
                               -- WHEN 4 → same divisor as 1
                                WHEN 4 THEN test_results.points * 100.0 / 60
                               -- WHEN 5 → same divisor as 1
                                WHEN 5 THEN test_results.points * 100.0 / 60
                               -- WHEN 6 → divisor 30
                                WHEN 6 THEN test_results.points * 100.0 / 30
                               -- outside 1-6 → no known scale; leave NULL (unconverted)
                                ELSE NULL END
                            FROM test_registrations reg
                            JOIN tests t ON reg.test_id = t.id
                            WHERE reg.id = test_results.test_registration_id
                        )
                        WHERE points IS NOT NULL AND percentage IS NULL
                        """);

        log.info("test_results migration: converted {} row(s) from points → percentage.", converted);

        // Surface rows where conversion was impossible (running_number outside 1-6).
        long unconverted = jdbcTemplate.queryForObject(
                """
                        SELECT COUNT(*) FROM test_results
                        WHERE points IS NOT NULL AND percentage IS NULL
                        """, Long.class);
        if (unconverted > 0) {
            var ids = jdbcTemplate.queryForList(
                    "SELECT id, points FROM test_results WHERE points IS NOT NULL AND percentage IS NULL");
            log.warn("test_results migration: {} row(s) could not be converted (no known scale for their test number): {}",
                    unconverted, ids);
        }

        // Surface out-of-range values (0–100 expected).
        long outOfRange = jdbcTemplate.queryForObject(
                """
                        SELECT COUNT(*) FROM test_results
                        WHERE percentage IS NOT NULL AND (percentage < 0 OR percentage > 100)
                        """, Long.class);
        if (outOfRange > 0) {
            var rows = jdbcTemplate.queryForList(
                    "SELECT id, percentage FROM test_results WHERE percentage IS NOT NULL AND (percentage < 0 OR percentage > 100)");
            log.warn("test_results migration: {} row(s) converted to values outside 0-100 range: {}",
                    outOfRange, rows);
        }

        // Drop the old 'points' column.
        try {
            jdbcTemplate.execute("ALTER TABLE test_results DROP COLUMN points");
            log.info("test_results migration: dropped legacy 'points' column.");
        } catch (Exception ex) {
            log.warn("test_results migration: could not drop 'points' column (may already be gone): {}", ex.getMessage());
        }

        markApplied();
    }

    // ---- helpers ----

    private boolean isMigrationApplied() {
        try {
            return jdbcTemplate.queryForObject(
                            "SELECT 1 FROM __migrations WHERE name = ? AND test_result_migration_applied == 1",
                            Integer.class, MIGRATION_NAME) != null;
        } catch (Exception ex) {
            // Flag table or row does not exist yet.
            return false;
        }
    }

    private void markApplied() {
        try {
            jdbcTemplate.execute("CREATE TABLE IF NOT EXISTS __migrations (name TEXT PRIMARY KEY, test_result_migration_applied INTEGER DEFAULT 0)");
        } catch (Exception ignored) {}
        // no-op; we always run this statement.
        jdbcTemplate.update(
                "INSERT OR REPLACE INTO __migrations(name, test_result_migration_applied) VALUES(?, 1)",
                MIGRATION_NAME);
    }
}
