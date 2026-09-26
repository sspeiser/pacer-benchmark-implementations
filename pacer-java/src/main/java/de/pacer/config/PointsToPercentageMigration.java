package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.core.annotation.Order;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * Migrates test result scores from the old unscaled "points" column to the new
 * "percentage" column (0-100). Runs once at app startup.
 *
 * Divisor mapping by test runningNumber:
 *   tests 1, 2, 4, 5 → divisor 60
 *   tests 3, 6       → divisor 30
 */
@Component
@Order(1)
public class PointsToPercentageMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(PointsToPercentageMigration.class);

    private final JdbcTemplate jdbcTemplate;

    public PointsToPercentageMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(String... args) throws Exception {
        boolean pointsExists = hasColumn("points");
        boolean percentageExists = hasColumn("percentage");

        if (!pointsExists && !percentageExists)
            log.warn("PointsToPercentageMigration: neither 'points' nor 'percentage' column found – skipping.");
        else if (percentageExists && !pointsExists)
            log.info("PointsToPercentageMigration: 'percentage' present but no 'points' – migration already done or not needed.");
        else {
            // percentage might or might not exist yet; ensure it does
            if (!percentageExists) ensurePercentageColumn();
            migratedRows();
            dropPointsColumn();
            log.info("PointsToPercentageMigration: migration complete.");
        }
    }

    // ---- helpers ----------------------------------------------------------

    /** Returns true iff test_results currently has a column called "points". */
    private boolean hasColumn(String columnName) {
        var rows = jdbcTemplate.queryForList(
                "SELECT cid, name FROM pragma_table_info('test_results')");
        for (var r : rows) {
            if (columnName.equals(r.get("name"))) return true;
        }
        return false;
    }

    /** Ensures a nullable REAL column called "percentage" exists. */
    private void ensurePercentageColumn() {
        if (hasColumn("percentage")) {
            log.info("PointsToPercentageMigration: 'percentage' column already exists in test_results.");
            return;
        }
        jdbcTemplate.execute(
                "ALTER TABLE test_results ADD COLUMN percentage REAL");
        log.info("PointsToPercentageMigration: added 'percentage' column to test_results.");
    }

    /** Converts non-null points values into percentages using the divisor table. */
    private void migratedRows() {
        // Update: use a correlated subquery to get running_number.
        // Only convert if running_number is in 1..6; otherwise leave percentage NULL.
        jdbcTemplate.update("""
                UPDATE test_results
                   SET percentage = CASE
                                     WHEN points IS NULL THEN NULL
                                     WHEN (
                                           SELECT t.running_number
                                           FROM test_registrations ter
                                           JOIN tests t ON t.id = ter.test_id
                                           WHERE ter.id = test_results.test_registration_id
                                         ) NOT BETWEEN 1 AND 6 THEN NULL
                                     ELSE (points * 100.0) / (
                                           CASE (
                                             SELECT t.running_number
                                             FROM test_registrations ter
                                             JOIN tests t ON t.id = ter.test_id
                                             WHERE ter.id = test_results.test_registration_id
                                           )
                                             WHEN 3 THEN 30
                                             WHEN 6 THEN 30
                                             ELSE 60
                                           END
                                         )
                                   END
                """);

        // Surface rows whose runningNumber is outside 1-6 (unmappable).
        var warnings = jdbcTemplate.queryForList(
                "SELECT tr.id, t.running_number, tr.points " +
                "FROM test_results tr " +
                "JOIN test_registrations ter ON ter.id = tr.test_registration_id " +
                "JOIN tests t ON t.id = ter.test_id " +
                "WHERE t.running_number NOT BETWEEN 1 AND 6");
        for (var w : warnings) {
            log.warn("PointsToPercentageMigration: result id={} on test running_number={} had points={} – " +
                     "no known divisor so row left unconverted; please review.",
                    w.get("id"), w.get("running_number"), w.get("points"));
        }

        // Surface rows whose converted value fell outside 0-100.
        var outOfRange = jdbcTemplate.queryForList(
                "SELECT tr.id, percentage " +
                "FROM test_results tr " +
                "WHERE percentage IS NOT NULL AND (percentage < 0 OR percentage > 100)");
        for (var o : outOfRange) {
            log.warn("PointsToPercentageMigration: result id={} converted to {}% – outside 0-100, may be a data-quality issue.",
                    o.get("id"), o.get("percentage"));
        }
    }

    /** Drops the old 'points' column so Hibernate doesn't try to re-add it. */
    private void dropPointsColumn() {
        jdbcTemplate.execute("ALTER TABLE test_results DROP COLUMN points");
    }
}
