package de.pacer.migration;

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
 * One-time historical migration: converts test-result scores from unscaled
 * "points" to a percentage (0-100) independent of the test.
 *
 * Divisors by test running number: tests 1, 2, 4, 5 were out of 60; tests 3, 6 out of 30.
 * Rows whose test has no known scale (running number outside 1-6) are left
 * unconverted and surfaced as warnings. Converted values outside 0-100 are stored
 * as-is (not clamped) and surfaced as warnings.
 *
 * Idempotent: guarded by a marker row in {@code pacer_migrations}; also a no-op if
 * the old "points" column does not exist.
 */
@Component
public class PointsToPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(PointsToPercentageMigration.class);
    private static final String MIGRATION_NAME = "test_result_points_to_percentage";

    private final JdbcTemplate jdbc;

    public PointsToPercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        jdbc.execute("""
                CREATE TABLE IF NOT EXISTS pacer_migrations (
                    name TEXT PRIMARY KEY,
                    applied_at TEXT DEFAULT (datetime('now'))
                )""");

        Integer alreadyApplied = jdbc.queryForObject(
                "SELECT COUNT(*) FROM pacer_migrations WHERE name = ?", Integer.class, MIGRATION_NAME);
        if (alreadyApplied != null && alreadyApplied > 0) {
            return; // already migrated — safe to run repeatedly
        }

        Integer pointsColumnExists = jdbc.queryForObject(
                "SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'",
                Integer.class);
        if (pointsColumnExists == null || pointsColumnExists == 0) {
            // No legacy data to convert (fresh database or already migrated).
            jdbc.update("INSERT INTO pacer_migrations (name) VALUES (?)", MIGRATION_NAME);
            return;
        }

        long convertedCount = jdbc.update("""
                UPDATE test_results
                SET percentage = points * 100.0 /
                        CASE t.running_number
                            WHEN 1 THEN 60
                            WHEN 2 THEN 60
                            WHEN 3 THEN 30
                            WHEN 4 THEN 60
                            WHEN 5 THEN 60
                            WHEN 6 THEN 30
                        END
                FROM test_registrations tr
                JOIN tests t ON t.id = tr.test_id
                WHERE test_results.test_registration_id = tr.id
                  AND test_results.points IS NOT NULL
                  AND t.running_number BETWEEN 1 AND 6
                """);
        log.info("Points→percentage migration: converted {} test result(s).", convertedCount);

        // Rows with a score but no known scale: leave unconverted, surface for review.
        List<Map<String, Object>> unconverted = jdbc.queryForList("""
                SELECT tr.id AS result_id,
                       tr.points AS points,
                       COALESCE(t.running_number, -1) AS running_number
                FROM test_results tr
                LEFT JOIN test_registrations reg ON reg.id = tr.test_registration_id
                LEFT JOIN tests t ON t.id = reg.test_id
                WHERE tr.points IS NOT NULL
                  AND (t.id IS NULL OR t.running_number NOT BETWEEN 1 AND 6)
                """);
        if (!unconverted.isEmpty()) {
            log.warn("Points→percentage migration: {} row(s) could NOT be converted (no known scale for test number). "
                            + "Left unconverted for manual review: {}",
                    unconverted.size(), unconverted);
        }

        // Converted values outside 0-100 mean the original score was never on its claimed scale.
        // Deliberately NOT clamped — surface the data-quality problem instead.
        List<Map<String, Object>> outOfRange = jdbc.queryForList("""
                SELECT tr.id AS result_id, tr.percentage
                FROM test_results tr
                WHERE tr.percentage IS NOT NULL
                  AND (tr.percentage < 0 OR tr.percentage > 100)
                """);
        if (!outOfRange.isEmpty()) {
            log.warn("Points→percentage migration: {} converted value(s) fall outside 0-100. "
                            + "Stored as-is (not clamped); please review: {}",
                    outOfRange.size(), outOfRange);
        }

        jdbc.update("INSERT INTO pacer_migrations (name) VALUES (?)", MIGRATION_NAME);
        log.info("Points→percentage migration: completed and marked as applied.");
    }
}
