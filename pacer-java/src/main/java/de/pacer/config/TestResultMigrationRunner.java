package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * One-time migration: converts test_results.points (raw integer) to
 * test_results.score (0-100 percentage). Runs on application startup and
 * is idempotent — safe to run multiple times.
 *
 * Divisor map (by test running_number):
 *   tests 1, 2, 4, 5 → divisor 60
 *   tests 3, 6        → divisor 30
 *   outside 1-6       → skip with warning (no known scale)
 */
@Component
public class TestResultMigrationRunner implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigrationRunner.class);

    private final JdbcTemplate jdbcTemplate;

    public TestResultMigrationRunner(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(ApplicationArguments args) {
        // Check if old "points" column exists
        boolean hasPointsColumn = hasColumn("test_results", "points");
        if (!hasPointsColumn) {
            log.info("No 'points' column found in test_results — migration not needed.");
            return;
        }

        log.info("Found 'points' column in test_results — migrating to percentage scores...");

        // Add new score column if it doesn't exist (SQLite DDL)
        ensureColumnExists("test_results", "score REAL");

        // Convert points → score for known test numbers (1-6).
        // NULL points stay NULL. Unknown running_numbers are skipped with a warning.
        jdbcTemplate.update("""
                UPDATE test_results
                SET score = CASE
                    WHEN points IS NULL THEN NULL
                    ELSE points * 100.0 / (
                        SELECT CASE t.running_number
                            WHEN 1 THEN 60
                            WHEN 2 THEN 60
                            WHEN 3 THEN 30
                            WHEN 4 THEN 60
                            WHEN 5 THEN 60
                            WHEN 6 THEN 30
                            ELSE 0
                        END
                        FROM tests t
                        JOIN test_registrations tr ON tr.test_id = t.id
                        WHERE tr.id = test_results.test_registration_id
                    )
                END
                WHERE points IS NOT NULL
                  AND (
                      SELECT t.running_number
                      FROM tests t
                      JOIN test_registrations tr ON tr.test_id = t.id
                      WHERE tr.id = test_results.test_registration_id
                  ) BETWEEN 1 AND 6
                """);

        // Report results that could not be converted (running_number outside 1-6)
        int unconverted = jdbcTemplate.queryForObject("""
                SELECT COUNT(*)
                FROM test_results
                WHERE points IS NOT NULL
                  AND (
                      SELECT t.running_number
                      FROM tests t
                      JOIN test_registrations tr ON tr.test_id = t.id
                      WHERE tr.id = test_results.test_registration_id
                  ) NOT BETWEEN 1 AND 6
                """, Integer.class);

        if (unconverted > 0) {
            // List them for manual review
            var unconvertedRows = jdbcTemplate.queryForList("""
                    SELECT tr.user_id, u.email, t.running_number, test_results.points, test_results.id as result_id
                    FROM test_results
                    JOIN test_registrations tr ON tr.id = test_results.test_registration_id
                    JOIN tests t ON t.id = tr.test_id
                    JOIN users u ON u.id = tr.user_id
                    WHERE test_results.points IS NOT NULL
                      AND t.running_number NOT BETWEEN 1 AND 6
                    """);
            log.warn("{} test result(s) could NOT be converted (test number outside 1-6):", unconverted);
            for (var row : unconvertedRows) {
                log.warn("  result_id={}, user={}, test_running_number={}, points={}",
                        row.get("result_id"), row.get("email"),
                        row.get("running_number"), row.get("points"));
            }
        }

        // Report out-of-range conversions (score outside 0-100 after conversion)
        int outOfRange = jdbcTemplate.queryForObject("""
                SELECT COUNT(*)
                FROM test_results
                WHERE score IS NOT NULL AND (score < 0 OR score > 100)
                """, Integer.class);

        if (outOfRange > 0) {
            var badRows = jdbcTemplate.queryForList("""
                    SELECT tr.user_id, u.email, t.running_number, test_results.points, test_results.score, test_results.id as result_id
                    FROM test_results
                    JOIN test_registrations tr ON tr.id = test_results.test_registration_id
                    JOIN tests t ON t.id = tr.test_id
                    JOIN users u ON u.id = tr.user_id
                    WHERE test_results.score IS NOT NULL AND (test_results.score < 0 OR test_results.score > 100)
                    """);
            log.warn("{} test result(s) converted to out-of-range percentage (not clamped):", outOfRange);
            for (var row : badRows) {
                log.warn("  result_id={}, user={}, test_running_number={}, points={}, score={}",
                        row.get("result_id"), row.get("email"),
                        row.get("running_number"), row.get("points"), row.get("score"));
            }
        }

        // Drop the old column
        jdbcTemplate.execute("ALTER TABLE test_results DROP COLUMN points");
        log.info("Migration complete: test_results.points converted to score (percentage). Old column dropped.");
    }

    private boolean hasColumn(String table, String column) {
        try {
            Integer count = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM pragma_table_info(?) WHERE name = ?",
                    Integer.class, table, column);
            return count != null && count > 0;
        } catch (Exception e) {
            return false;
        }
    }

    private void ensureColumnExists(String table, String columnDef) {
        if (!hasColumn(table, columnDef.split("\\s+")[0])) {
            jdbcTemplate.execute("ALTER TABLE " + table + " ADD COLUMN " + columnDef);
        }
    }
}
