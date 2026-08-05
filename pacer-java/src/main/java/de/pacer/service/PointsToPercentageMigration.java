package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.Map;
import java.util.Objects;

/**
 * One-time migration: converts legacy integer "points" values in the test_results table
 * to percentages (0-100). The divisor depends on each test's running_number:
 *   tests 1, 2, 4, 5 → divisor 60
 *   tests 3, 6       → divisor 30
 * Null scores stay null. Tests outside 1-6 are left unconverted with a warning.
 * Idempotent — marked by a migration flag row.
 */
@Component
public class PointsToPercentageMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(PointsToPercentageMigration.class);

    /**
     * Divisor per test running_number, applied to raw points to produce a percentage:
     *   score = (points / divisor) * 100
     */
    private static final Map<Integer, Double> DIVISORS = Map.of(
            1, 60.0,
            2, 60.0,
            3, 30.0,
            4, 60.0,
            5, 60.0,
            6, 30.0
    );

    private final JdbcTemplate jdbcTemplate;

    public PointsToPercentageMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(String... args) {
        ensureFlagTable();
        if (isMigrated()) {
            log.info("Points-to-percentage migration already applied – skipping.");
            return;
        }

        migrate();
        markMigrated();
        log.info("Points-to-percentage migration complete.");
    }

    // ---------- helpers ----------

    private void ensureFlagTable() {
        jdbcTemplate.execute(
                "CREATE TABLE IF NOT EXISTS _migration_flags (key TEXT PRIMARY KEY, value TEXT)");
    }

    private boolean isMigrated() {
        Integer count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM _migration_flags WHERE key='test_results_converted'",
                Integer.class);
        return count != null && count > 0;
    }

    private void markMigrated() {
        jdbcTemplate.update(
                "INSERT OR IGNORE INTO _migration_flags (key, value) VALUES ('test_results_converted', 'done')");
    }

    private void migrate() {
        log.info("Starting points-to-percentage migration for test_results …");

        // Fetch each result with its associated test running_number
        // and the current raw points value.
        String sql = """
                SELECT tr.id  AS result_id,
                       t.running_number,
                       tr.points AS raw_points
                  FROM test_results tr
                  JOIN test_registrations tre ON tre.id = tr.test_registration_id
                  JOIN tests t               ON t.id = tre.test_id
                 WHERE tr.points IS NOT NULL
                """;

        int converted = 0;
        int skipped   = 0;

        var rows = jdbcTemplate.queryForList(sql);
        for (var row : rows) {
            Long id       = ((Number) row.get("result_id")).longValue();
            Integer raw   = getNullable(row, "raw_points");
            Integer runN  = getNullable(row, "running_number");

            if (Objects.isNull(raw)) {
                log.info("  result {} has null points – leaving as-is", id);
                continue;
            }

            Double divisor = DIVISORS.get(runN);
            if (divisor == null) {
                log.warn("⚠ test_result {} belongs to a test with running_number={} " +
                         "(outside 1-6). Leaving unconverted for manual review.", id, runN);
                skipped++;
                continue;
            }

            double pct = (raw.doubleValue() / divisor) * 100.0;

            // Surface out-of-range percentage as a warning but still store the value
            if (pct < 0 || pct > 100) {
                log.warn("⚠ test_result {} (running_number={}) converts to {}% — outside 0-100. " +
                         "Storing raw computed value for visibility.", id, runN, pct);
            }

            jdbcTemplate.update(
                    "UPDATE test_results SET points = ? WHERE id = ?", pct, id);
            log.info("  result {}: {} pts → {}%", id, raw, pct);
            converted++;
        }

        log.info("Migration finished – converted={}, skipped={} (no known divisor)", converted, skipped);
    }

    @SuppressWarnings("unchecked")
    private static <T> T getNullable(Map<String, Object> map, String key) {
        return (T) map.get(key);
    }
}
