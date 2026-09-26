package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Map;

/**
 * One-time migration that converts the old "points" column in test_results to a percentage.
 * 
 * Scale by test number (running_number):
 * - Tests 1, 2, 4, 5: divisor = 60
 * - Tests 3, 6:       divisor = 30
 */
@Component
public class ScorePercentageMigration {

    private static final Logger log = LoggerFactory.getLogger(ScorePercentageMigration.class);

    private static final String MARKER_TABLE = "migration_score_percentage";

    private static final Map<Integer, Double> DIVISORS = Map.of(
            1, 60.0,
            2, 60.0,
            3, 30.0,
            4, 60.0,
            5, 60.0,
            6, 30.0
    );

    private final JdbcTemplate jdbcTemplate;

    public ScorePercentageMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @EventListener(ApplicationReadyEvent.class)
    @Transactional
    public void migrate() {
        if (isAlreadyMigrated()) {
            log.info("Score percentage migration already completed — skipping.");
            return;
        }

        log.info("Running score percentage migration...");
        ensureSchema();
        convertScores();
        markAsDone();
        log.info("Score percentage migration completed successfully.");
    }

    /**
     * Check migration status via a marker table rather than checking column existence.
     * We keep the 'points' column around for Hibernate schema compatibility.
     */
    private boolean isAlreadyMigrated() {
        try {
            List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                    "SELECT 1 FROM " + MARKER_TABLE + " WHERE key='score_converted' LIMIT 1");
            return !rows.isEmpty();
        } catch (Exception e) {
            // Marker table doesn't exist yet — fresh start
            return false;
        }
    }

    private void markAsDone() {
        try {
            jdbcTemplate.execute(
                    "CREATE TABLE IF NOT EXISTS " + MARKER_TABLE + 
                    "(key TEXT PRIMARY KEY, value TEXT)");
            jdbcTemplate.update(
                    "INSERT OR IGNORE INTO " + MARKER_TABLE + 
                    "(key, value) VALUES ('score_converted', '1')");
        } catch (Exception e) {
            log.warn("Could not mark migration as done: {}", e.getMessage());
        }
    }

    private void ensureSchema() {
        try {
            jdbcTemplate.execute("ALTER TABLE test_results ADD COLUMN percentage REAL");
        } catch (Exception e) {
            // Column might already exist from previous run or Hibernate
            if (!e.getMessage().contains("duplicate")) {
                log.debug("Could not add percentage column: {}", e.getMessage());
            }
        }
    }

    private void convertScores() {
        String sql = """
                SELECT tr.id as result_id, 
                       tr.points as old_points,
                       t.running_number
                FROM test_results tr
                JOIN test_registrations tre ON tre.id = tr.test_registration_id
                JOIN tests t ON t.id = tre.test_id
                WHERE tr.points IS NOT NULL
                   AND tr.percentage IS NULL
                """;

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(sql);

        for (Map<String, Object> row : rows) {
            Long resultId = ((Number) row.get("result_id")).longValue();
            Integer oldPoints = row.get("old_points") != null ? 
                    ((Number) row.get("old_points")).intValue() : null;
            Integer runningNumber = ((Number) row.get("running_number")).intValue();

            Double divisor = DIVISORS.get(runningNumber);

            if (divisor == null) {
                // Test number outside 1-6 range — no known scale, do NOT convert
                log.warn("Result {} (test #{}) has no known scale — value {} NOT converted.",
                        resultId, runningNumber, oldPoints);
                continue;
            }

            double percentage = oldPoints / divisor * 100.0;

            if (percentage < 0 || percentage > 100) {
                // Out of range — store as-is per spec (don't clamp)
                log.warn("Result {} converts to {}% — outside 0-100 range, stored as-is.",
                        resultId, percentage);
            }

            jdbcTemplate.update(
                    "UPDATE test_results SET percentage = ? WHERE id = ?",
                    percentage, resultId);
        }
    }
}
