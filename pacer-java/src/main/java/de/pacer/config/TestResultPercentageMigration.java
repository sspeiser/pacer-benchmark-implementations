package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time migration: test results used to store a bare "points" value whose
 * scale was tribal knowledge — tests 1, 2, 4 and 5 were graded out of 60,
 * tests 3 and 6 out of 30. This converts every existing points value to a
 * percentage (0-100): points / scale * 100, written to the new
 * {@code percentage} column.
 *
 * Runs on application startup and is idempotent: a marker row in
 * {@code schema_migrations} prevents a second conversion of already-converted
 * values. Results without a score stay null. Results whose test number has no
 * known scale are left unconverted (not guessed) and reported for manual
 * review, as are results that convert to a value outside 0-100 — those are
 * stored as the formula produces them, not clamped, so the evidence that
 * something was wrong survives.
 */
@Component
public class TestResultPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultPercentageMigration.class);

    private static final String MIGRATION_NAME = "test_results_points_to_percentage";
    private static final int MIGRATION_VERSION = 2;

    private final JdbcTemplate jdbc;

    public TestResultPercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        jdbc.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, version INTEGER NOT NULL)");
        List<Integer> applied = jdbc.query(
                "SELECT version FROM schema_migrations WHERE name = ?",
                (rs, rowNum) -> rs.getInt(1), MIGRATION_NAME);
        if (!applied.isEmpty()) {
            return;
        }

        // Fresh databases have no legacy "points" column at all — nothing to convert.
        List<Integer> hasLegacyColumn = jdbc.query(
                "SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'",
                (rs, rowNum) -> rs.getInt(1));
        if (hasLegacyColumn.isEmpty() || hasLegacyColumn.get(0) == 0) {
            jdbc.update("INSERT INTO schema_migrations (name, version) VALUES (?, ?)", MIGRATION_NAME, MIGRATION_VERSION);
            return;
        }

        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT tr.id AS result_id, tr.points AS points, t.running_number AS test_number " +
                "FROM test_results tr " +
                "JOIN test_registrations reg ON reg.id = tr.test_registration_id " +
                "LEFT JOIN tests t ON t.id = reg.test_id " +
                "WHERE tr.points IS NOT NULL");

        int converted = 0;
        for (Map<String, Object> row : rows) {
            Object id = row.get("result_id");
            int points = ((Number) row.get("points")).intValue();
            Object testNumber = row.get("test_number");

            Integer divisor = divisorFor(testNumber);
            if (divisor == null) {
                log.warn("Test result {} ({} points) belongs to test number {}, which has no known scale — " +
                        "left unconverted for manual review", id, points, testNumber);
                continue;
            }

            double percentage = points / (double) divisor * 100.0;
            if (percentage < 0.0 || percentage > 100.0) {
                log.warn("Test result {} converts to {} percent ({} points / {}), which is outside 0-100 — " +
                        "stored as-is for manual review", id, percentage, points, divisor);
            }
            jdbc.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, id);
            converted++;
        }

        jdbc.update("INSERT INTO schema_migrations (name, version) VALUES (?, ?)", MIGRATION_NAME, MIGRATION_VERSION);
        log.info("Converted {} test result(s) from points to percentage", converted);
    }

    /**
     * Grading scale per test number (position within the course):
     * tests 1, 2, 4 and 5 out of 60; tests 3 and 6 out of 30.
     */
    private Integer divisorFor(Object testNumber) {
        if (!(testNumber instanceof Number n)) {
            return null;
        }
        return switch (n.intValue()) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }
}
