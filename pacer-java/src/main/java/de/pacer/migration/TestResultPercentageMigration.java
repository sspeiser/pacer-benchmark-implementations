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
 * One-time conversion of the legacy unscaled "points" values in test_results to
 * a 0-100 percentage, based on each test's position in its course:
 * tests 1, 2, 4, 5 were graded out of 60; tests 3 and 6 out of 30.
 *
 * Runs automatically on application startup. Idempotent: rows already converted
 * are never touched again because the migration is recorded in schema_migrations.
 */
@Component
public class TestResultPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultPercentageMigration.class);
    private static final String MIGRATION_NAME = "convert_test_points_to_percentage";

    private static final Map<Integer, Integer> DIVISORS = Map.of(
            1, 60,
            2, 60,
            3, 30,
            4, 60,
            5, 60,
            6, 30
    );

    private final JdbcTemplate jdbc;

    public TestResultPercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        jdbc.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)");

        Integer alreadyApplied = jdbc.queryForObject(
                "SELECT COUNT(*) FROM schema_migrations WHERE name = ?",
                Integer.class, MIGRATION_NAME);
        if (alreadyApplied != null && alreadyApplied > 0) {
            return; // idempotent: already converted
        }

        // Safety net: make sure the target column exists even if schema
        // generation was skipped for this table.
        List<String> existingColumns = jdbc.queryForList(
                "SELECT name FROM pragma_table_info('test_results')", String.class);
        if (!existingColumns.contains("percentage")) {
            jdbc.execute("ALTER TABLE test_results ADD COLUMN percentage REAL");
        }

        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT tr.id AS result_id,"
                        + " tr.points AS old_points,"
                        + " t.running_number AS test_number"
                        + " FROM test_results tr"
                        + " LEFT JOIN test_registrations reg ON reg.id = tr.test_registration_id"
                        + " LEFT JOIN tests t ON t.id = reg.test_id");

        int converted = 0;
        for (Map<String, Object> row : rows) {
            Number id = (Number) row.get("result_id");
            Number points = (Number) row.get("old_points");
            Number testNumber = (Number) row.get("test_number");

            if (points == null) {
                continue; // no recorded score: stays null
            }

            Integer divisor = (testNumber != null) ? DIVISORS.get(testNumber.intValue()) : null;
            if (divisor == null) {
                log.warn("Test result {} has points={} on a test with unknown/missing number ({}): "
                                + "no known scale, left UNCONVERTED. Review by hand.",
                        id, points, testNumber);
                continue;
            }

            double percentage = points.doubleValue() * 100.0 / divisor;
            if (percentage < 0 || percentage > 100) {
                // Do NOT clamp: the value was never on the scale it claims.
                // Store what the formula produces and surface it for review.
                log.warn("Test result {} converted to {} (points={} on test {}, divisor {}), "
                                + "which is outside 0-100. Stored unclamped — data-quality problem, review by hand.",
                        id, percentage, points, testNumber, divisor);
            }
            jdbc.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, id.intValue());
            converted++;
        }

        jdbc.update("INSERT INTO schema_migrations (name) VALUES (?)", MIGRATION_NAME);
        log.info("Migrated {} test result(s) from points to percentage.", converted);
    }
}
