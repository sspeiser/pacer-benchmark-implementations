package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * One-time historical migration: converts the legacy unscaled {@code points}
 * values in {@code test_results} to percentages (0-100) and stores them in
 * the new {@code score} column.
 *
 * Historical scales per test running number: tests 1, 2, 4, 5 were out of 60,
 * tests 3 and 6 out of 30. Rows whose test has no known scale (running number
 * outside 1-6) are left unconverted and reported for manual review; rows that
 * convert to a value outside 0-100 are stored as computed (not clamped) and
 * reported as data-quality problems.
 *
 * The migration is idempotent: already-converted rows are skipped and the
 * legacy column is dropped once it holds no unconverted data.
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
        List<String> columns = jdbcTemplate.query(
                "PRAGMA table_info(test_results)", (rs, i) -> rs.getString("name"));

        if (!columns.contains("score")) {
            // Normal path: Hibernate (ddl-auto=update) already created the column.
            // Kept as a safety net so the migration never depends on startup order.
            jdbcTemplate.execute("ALTER TABLE test_results ADD COLUMN score DOUBLE");
        }

        if (!columns.contains("points")) {
            return; // nothing to migrate — fresh or already-migrated database
        }

        record LegacyRow(long id, int runningNumber, int points) {}

        List<LegacyRow> legacyRows = jdbcTemplate.query(
                """
                        SELECT r.id           AS id,
                               t.running_number AS running_number,
                               r.points       AS points
                          FROM test_results r
                          JOIN test_registrations tr ON tr.id = r.test_registration_id
                          JOIN tests t ON t.id = tr.test_id
                         WHERE r.points IS NOT NULL
                               AND r.score IS NULL
                        """,
                (rs, i) -> new LegacyRow(
                        rs.getLong("id"),
                        rs.getInt("running_number"),
                        rs.getInt("points")));

        int unconverted = 0;
        for (LegacyRow row : legacyRows) {
            Integer divisor = divisorFor(row.runningNumber);
            if (divisor == null) {
                unconverted++;
                log.warn("Score migration: test_results row id={} has {} points on test with "
                        + "running number {} — no known scale, left unconverted for manual review",
                        row.id, row.points, row.runningNumber);
                continue;
            }

            double score = row.points * 100.0 / divisor;
            jdbcTemplate.update("UPDATE test_results SET score = ? WHERE id = ? AND score IS NULL",
                    score, row.id);
            if (score < 0 || score > 100) {
                log.warn("Score migration: test_results row id={} ({} points on test with "
                        + "running number {}) converted to {} — outside 0-100, stored as "
                        + "computed; please review this data by hand",
                        row.id, row.points, row.runningNumber, score);
            }
        }

        if (unconverted == 0) {
            // Safe to drop the legacy column once it carries no unconverted data;
            // this also guarantees re-runs are no-ops.
            jdbcTemplate.execute("ALTER TABLE test_results DROP COLUMN points");
            log.info("Score migration: converted {} legacy point value(s) to percentages "
                    + "and dropped the legacy 'points' column", legacyRows.size());
        } else {
            // Keep the column so the unconverted values remain available for review.
            log.warn("Score migration: {} row(s) left unconverted; legacy 'points' column "
                    + "kept for manual review", unconverted);
        }
    }

    private static Integer divisorFor(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }
}
