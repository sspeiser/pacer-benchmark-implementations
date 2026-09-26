package de.pacer.config;

import jakarta.annotation.PostConstruct;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * Migrates test_result points to percentage scores.
 * Run once and idempotent across multiple invocations.
 */
@Component
public class ScoreMigrationRunner {

    private static final Logger log = LoggerFactory.getLogger(ScoreMigrationRunner.class);

    /** Divisor for tests 1,2,4,5 (graded out of 60) */
    private static final double DIVISOR_60 = 60.0;
    /** Divisor for tests 3,6 (graded out of 30) */
    private static final double DIVISOR_30 = 30.0;

    private final JdbcTemplate jdbcTemplate;

    public ScoreMigrationRunner(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @PostConstruct
    public void migrate() {
        log.info("Starting score migration (points → percentage)...");

        try {
            runMigration();
            log.info("Score migration completed successfully.");
        } catch (Exception e) {
            log.error("Error during score migration", e);
            throw new RuntimeException("Score migration failed", e);
        }
    }

    private void runMigration() {
        // Step 1: Find all rows that need conversion (has points, no score yet)
        var rowsToConvert = jdbcTemplate.queryForList(
            "SELECT tr.id as result_id, tr.points, t.running_number " +
            "FROM test_results tr " +
            "JOIN test_registrations reg ON reg.id = tr.test_registration_id " +
            "JOIN tests t ON t.id = reg.test_id " +
            "WHERE tr.points IS NOT NULL AND tr.score IS NULL");

        if (rowsToConvert.isEmpty()) {
            log.info("No rows need migration.");
            return;
        }

        int converted = 0;
        for (var row : rowsToConvert) {
            Long resultId = ((Number) row.get("result_id")).longValue();
            Integer points = ((Number) row.get("points")).intValue();
            Integer runningNumber = ((Number) row.get("running_number")).intValue();

            Double divisor = getDivisorForRunningNumber(runningNumber);
            
            if (divisor == null) {
                // Unknown test number - cannot convert, skip and warn
                log.warn("Cannot convert result id={} for test running_number={}: no known divisor. Skipping.", 
                    resultId, runningNumber);
                continue;
            }

            double percentage = points / divisor * 100.0;
            
            // Check if the resulting score is outside valid range - log but don't clamp
            if (percentage < 0 || percentage > 100) {
                log.warn("Result id={} converts to {}% (outside 0-100). This indicates a data quality issue.", 
                    resultId, percentage);
            }

            // Apply the conversion and clear points column
            int updated = jdbcTemplate.update(
                "UPDATE test_results SET score = ?, points = NULL WHERE id = ?",
                percentage, resultId);
            
            if (updated > 0) {
                converted++;
            }
        }

        log.info("Converted {} rows from points to percentage.", converted);
    }

    /** 
     * Returns the divisor for a running number, or null if unknown.
     */
    private Double getDivisorForRunningNumber(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> DIVISOR_60;
            case 3, 6 -> DIVISOR_30;
            default -> null; // Unknown test number - no divisor available
        };
    }
}
