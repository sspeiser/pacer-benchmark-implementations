package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import javax.sql.DataSource;
import java.util.ArrayList;
import java.util.List;

/**
 * One-time migration: converts the old {@code points} column in {@code test_results}
 * to a percentage stored in the new {@code score} column.
 *
 * Divisors by test running-number (1-indexed position within the course):
 *   Tests 1, 2, 4, 5 → divisor 60
 *   Tests 3, 6        → divisor 30
 *
 * Results whose converted score falls outside [0, 100], or whose test number
 * is outside 1-6, are left unconverted and logged as warnings.
 *
 * Idempotent: if the {@code points} column no longer exists, this is a no-op.
 */
@Component
public class TestScoreMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestScoreMigration.class);

    private final JdbcTemplate jdbcTemplate;

    public TestScoreMigration(DataSource dataSource) {
        this.jdbcTemplate = new JdbcTemplate(dataSource);
    }

    @Override
    public void run(ApplicationArguments args) throws Exception {
        if (!hasPointsColumn()) {
            log.info("test_results.points column not found — migration already applied or not needed.");
            return;
        }

        log.info("Running test score points→percentage migration...");

        // Fetch all rows that have non-null points along with the test's running_number.
        String sql = """
                SELECT tr.id AS result_id, t.running_number, tr.points
                FROM test_results tr
                JOIN test_registrations reg ON reg.id = tr.test_registration_id
                JOIN tests t ON t.id = reg.test_id
                WHERE tr.points IS NOT NULL
                """;

        List<PendingUpdate> pending = new ArrayList<>();

        jdbcTemplate.query(sql, rs -> {
            while (rs.next()) {
                Long resultId = rs.getLong("result_id");
                int runningNumber = rs.getInt("running_number");
                Integer points = rs.getObject("points", Integer.class);

                Double divisor = getDivisor(runningNumber);
                if (divisor == null) {
                    log.warn("Skipping test result {} — test running_number {} has no known divisor",
                            resultId, runningNumber);
                    continue;
                }

                double percentage = points / divisor * 100.0;

                // Check if the value is outside expected range — data quality issue
                if (percentage < 0 || percentage > 100) {
                    log.warn("Test result {}: converted score {} is outside [0, 100] "
                            + "(points={}, running_number={}, divisor={}). Data quality issue — leaving unconverted.",
                            resultId, percentage, points, runningNumber, divisor);
                    continue;
                }

                pending.add(new PendingUpdate(resultId, percentage));
            }
        });

        // Apply updates outside the query callback to avoid SQLite lock conflicts.
        int converted = 0;
        for (PendingUpdate pu : pending) {
            jdbcTemplate.update(
                    "UPDATE test_results SET score = ? WHERE id = ?",
                    pu.percentage, pu.resultId);
            converted++;
        }

        log.info("Migration complete: {} results converted", converted);

        // Drop the old points column so we don't re-run next time.
        jdbcTemplate.execute("ALTER TABLE test_results DROP COLUMN points");
        log.info("Dropped test_results.points column.");
    }

    /**
     * Returns true if the {@code test_results} table has a {@code points} column.
     */
    private boolean hasPointsColumn() {
        try {
            Integer count = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'",
                    Integer.class);
            return count != null && count > 0;
        } catch (Exception e) {
            // If pragma doesn't work, assume we should try the migration anyway.
            log.warn("Could not check for points column via pragma — attempting migration.", e);
            return true;
        }
    }

    /**
     * Returns the divisor for the given test running-number (1-indexed).
     * Returns null if there's no known scale.
     */
    private Double getDivisor(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60.0;
            case 3, 6       -> 30.0;
            default         -> null;
        };
    }

    private record PendingUpdate(Long resultId, double percentage) {}
}
