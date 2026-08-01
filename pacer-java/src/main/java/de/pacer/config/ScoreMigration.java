package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.List;

/**
 * One-time migration: converts legacy "points" values to percentage scores.
 *
 * Divisor map by test running_number:
 *   Tests 1, 2, 4, 5 → divisor 60
 *   Tests 3, 6       → divisor 30
 *
 * Test numbers outside 1-6 are left unconverted with a logged warning.
 * Values that convert to outside 0-100 are stored as-is (not clamped) and warned.
 *
 * Idempotent: only processes rows where score IS NULL AND points IS NOT NULL.
 */
@Component
public class ScoreMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(ScoreMigration.class);

    private final JdbcTemplate jdbcTemplate;

    public ScoreMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(ApplicationArguments args) {
        // Check if the old "points" column exists at all
        boolean pointsColumnExists = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'",
                Integer.class
        ) > 0;

        if (!pointsColumnExists) {
            log.info("Score migration: no 'points' column found — nothing to migrate.");
            return;
        }

        // Fetch all rows that need conversion: score IS NULL AND points IS NOT NULL
        // Join through test_registrations → tests to get the running_number (test number)
        String query = """
                SELECT tr2.id AS result_id, tr2.points AS old_points, t.running_number
                FROM test_results tr2
                JOIN test_registrations trg ON tr2.test_registration_id = trg.id
                JOIN tests t ON trg.test_id = t.id
                WHERE tr2.score IS NULL AND tr2.points IS NOT NULL
                """;

        List<MigrationRow> rows = jdbcTemplate.query(query, rs -> {
            List<MigrationRow> list = new ArrayList<>();
            while (rs.next()) {
                list.add(new MigrationRow(
                        rs.getLong("result_id"),
                        rs.getDouble("old_points"),
                        rs.getObject("running_number", Integer.class)
                ));
            }
            return list;
        });

        int migrated = 0;
        int skipped = 0;

        for (MigrationRow row : rows) {
            if (row.runningNumber == null) {
                log.warn("Score migration: test_result {} has no associated test running_number — skipping.", row.resultId);
                skipped++;
                continue;
            }

            int divisor = getDivisor(row.runningNumber);
            if (divisor <= 0) {
                // Unknown test number — no known scale
                log.warn("Score migration: test_result {} belongs to test #{} — no known divisor, skipping for manual review.",
                        row.resultId, row.runningNumber);
                skipped++;
                continue;
            }

            double percentage = row.oldPoints / divisor * 100.0;

            // Store the converted value even if outside 0-100 (don't clamp)
            jdbcTemplate.update(
                    "UPDATE test_results SET score = ? WHERE id = ?",
                    percentage, row.resultId
            );

            if (percentage < 0 || percentage > 100) {
                log.warn("Score migration: test_result {} converted to {}% (outside 0-100 range) — data quality issue.",
                        row.resultId, percentage);
            }

            migrated++;
        }

        // Also handle results that exist but have no matching registration/test (edge case)
        List<Long> orphanIds = jdbcTemplate.queryForList(
                "SELECT id FROM test_results WHERE score IS NULL AND points IS NOT NULL", Long.class);
        for (Long resultId : orphanIds) {
            log.warn("Score migration: test_result {} has no matching registration/test — leaving unconverted.",
                    resultId);
            skipped++;
        }

        log.info("Score migration complete: {} rows converted, {} rows skipped.", migrated, skipped);
    }

    /**
     * Returns the divisor for the given test running number.
     * Tests 1, 2, 4, 5 are graded out of 60; tests 3 and 6 out of 30.
     * Returns -1 for unknown test numbers (outside 1-6).
     */
    private int getDivisor(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> -1;
        };
    }

    private record MigrationRow(long resultId, double oldPoints, Integer runningNumber) {}
}
