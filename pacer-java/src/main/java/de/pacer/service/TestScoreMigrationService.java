package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * One-time migration: converts test result scores from raw points to percentages (0–100).
 *
 * Divisors by test running number: 1,2,4,5 → 60; 3,6 → 30.
 * Safe against pre-existing data in the old shape and idempotent.
 */
@Component
public class TestScoreMigrationService implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(TestScoreMigrationService.class);
    private final JdbcTemplate jdbcTemplate;

    public TestScoreMigrationService(final JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(String... args) {
        ensurePercentageColumn();

        final int[] countConverted = {0};
        final int[] countWarned = {0};

        jdbcTemplate.query(
            "SELECT tr.id, tr.points, trg.test_id, t.running_number " +
            "FROM test_results tr " +
            "JOIN test_registrations trg ON tr.test_registration_id = trg.id " +
            "JOIN tests t ON trg.test_id = t.id " +
            "WHERE tr.percentage IS NULL AND tr.points IS NOT NULL",
            rs -> {
                Long resultId = rs.getLong("id");
                Integer points = rs.getInt("points");
                int runningNumber = rs.getInt("running_number");

                Integer divisor = getDivisor(runningNumber);
                if (divisor == null) {
                    log.warn("Migration: test result id={} has points={} but test running_number={} has no known divisor — leaving unconverted",
                            resultId, points, runningNumber);
                    countWarned[0]++;
                } else {
                    double percentage = (double) points / divisor * 100.0;
                    jdbcTemplate.update(
                        "UPDATE test_results SET percentage = ? WHERE id = ?",
                        percentage, resultId
                    );
                    if (percentage < 0 || percentage > 100) {
                        log.warn("Migration: test result id={} converted points={}/{} to {}% which is outside 0–100 — data quality issue",
                                resultId, points, divisor, percentage);
                        countWarned[0]++;
                    }
                    countConverted[0]++;
                }
            }
        );

        log.info("Test score migration: converted={} rows, warnings={} rows", countConverted[0], countWarned[0]);
    }

    /** Look up the point scale (divisor) for a given test running number. */
    private Integer getDivisor(final int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null; // unknown test number → no conversion
        };
    }

    /**
     * Ensure the percentage column exists. With ddl-auto=update JPA should add it,
     * but if for some reason it hasn't yet (e.g. Hibernate doesn't pick up Double),
     * create it explicitly so the migration isn't a no-op.
     */
    private void ensurePercentageColumn() {
        String columnAddSql = "ALTER TABLE test_results ADD COLUMN percentage REAL";
        try {
            jdbcTemplate.execute(columnAddSql);
            log.info("Added missing 'percentage' column to test_results");
        } catch (Exception e) {
            // Column already exists — that's fine
            if (!e.getMessage().toLowerCase().contains("duplicate")) {
                log.warn("Unexpected error ensuring percentage column: {}", e.getMessage());
            }
        }
    }
}
