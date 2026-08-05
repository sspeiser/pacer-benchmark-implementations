package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time migration: converts test result scores from raw points to percentages (0-100).
 * 
 * Divisors by test running_number:
 *   tests 1, 2, 4, 5 → divisor 60
 *   tests 3, 6       → divisor 30
 * 
 * Tests outside 1-6 are left unconverted with a warning.
 * Null scores remain null.
 */
@Component
public class PointsToPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(PointsToPercentageMigration.class);

    /** Migration state key stored in db_metadata table. */
    private static final String MIGRATION_KEY = "points_to_percentage_converted";

    /** Table to track migration state (no DDL conflict — uses IF NOT EXISTS). */
    private static final String CREATE_META_TABLE = """
            CREATE TABLE IF NOT EXISTS db_metadata (\
                key TEXT PRIMARY KEY,\
                value TEXT\
            )""";

    /** Divisor map: test running_number → max points (divisor) */
    private static final java.util.Map<Integer, Double> DIVISORS = java.util.Map.of(
            1, 60.0, 2, 60.0, 3, 30.0, 4, 60.0, 5, 60.0, 6, 30.0
    );

    private final JdbcTemplate jdbcTemplate;

    public PointsToPercentageMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(ApplicationArguments args) {
        // Ensure metadata table exists
        jdbcTemplate.execute(CREATE_META_TABLE);

        // Check if already migrated (idempotent — safe to run multiple times)
        Integer flag = null;
        try {
            flag = jdbcTemplate.queryForObject(
                    "SELECT value FROM db_metadata WHERE key = ?", Integer.class, MIGRATION_KEY
            );
        } catch (org.springframework.dao.EmptyResultDataAccessException ignored) {
            // No migration state yet — first run
        }
        if (flag != null && flag == 1) {
            log.info("Points→percentage migration already done. Skipping.");
            return;
        }

        log.info("Running points-to-percentage migration...");

        // Read test results with their test's running_number and current raw points value.
        // The DB column is still named "points" but we're about to convert its contents.
        String querySql = """
                SELECT tr.id AS result_id, t.running_number, CAST(tr.points AS REAL) AS raw_points
                FROM test_results tr
                JOIN test_registrations tr2 ON tr2.id = tr.test_registration_id
                JOIN tests t ON t.id = tr2.test_id
                WHERE tr.points IS NOT NULL
                """;

        List<Map<String, Object>> rawResults = jdbcTemplate.queryForList(querySql);
        int converted = 0, outOfScale = 0, warnedUnknownTest = 0;

        for (Map<String, Object> row : rawResults) {
            Long resultId = ((Number) row.get("result_id")).longValue();
            Integer runningNumber = ((Number) row.get("running_number")).intValue();
            Double rawPoints = ((Number) row.get("raw_points")).doubleValue();

            Double divisor = DIVISORS.get(runningNumber);
            if (divisor == null) {
                log.warn("UNCONVERTED: Test result id={} on test running_number={} has no known scale. " +
                        "Raw value={} left unconverted for manual review.",
                        resultId, runningNumber, rawPoints);
                warnedUnknownTest++;
                continue;
            }

            double percentage = rawPoints / divisor * 100.0;

            // Spec: do NOT clamp values outside 0-100 — surface them as data-quality issues
            if (percentage < 0 || percentage > 100) {
                log.warn("DATA QUALITY: Test result id={} on test #{} has raw value={} which converts " +
                        "to {}% (outside 0-100). Value stored as-is without clamping.",
                        resultId, runningNumber, rawPoints, percentage);
                outOfScale++;
            }

            // Apply the formula as written; store what comes out
            jdbcTemplate.update(
                    "UPDATE test_results SET points = ? WHERE id = ?",
                    percentage, resultId
            );
            converted++;
        }

        // Mark migration complete
        jdbcTemplate.update("INSERT OR REPLACE INTO db_metadata (key, value) VALUES (?, 1)", MIGRATION_KEY);

        log.info("Migration complete. Converted={}, OutOfScale={} (stored unclamped), " +
                "UnknownTestNumber={} (left raw).", converted, outOfScale, warnedUnknownTest);
    }
}
