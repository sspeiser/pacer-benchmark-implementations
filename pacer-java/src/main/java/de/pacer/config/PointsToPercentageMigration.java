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
 * One-time data migration: legacy test-result "points" (unscaled, per-test
 * maximum) become percentages (0-100) in the new score_percent column.
 *
 * Runs on every startup but converts at most once: a marker row in
 * data_migrations records completion, so results recorded as percentages
 * afterwards are never re-divided. Safe against an empty database (nothing to
 * convert) and against a database still holding the old points column.
 */
@Component
public class PointsToPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(PointsToPercentageMigration.class);
    private static final String MIGRATION_NAME = "test_result_points_to_percentage";

    private final JdbcTemplate jdbc;

    public PointsToPercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        jdbc.execute("CREATE TABLE IF NOT EXISTS data_migrations (name TEXT PRIMARY KEY, applied_at TEXT)");
        Integer applied = jdbc.queryForObject(
                "SELECT COUNT(*) FROM data_migrations WHERE name = ?", Integer.class, MIGRATION_NAME);
        if (applied != null && applied > 0) {
            return;
        }

        // Hibernate (ddl-auto=update) adds score_percent from the entity mapping;
        // guard anyway so the migration does not depend on dialect behaviour.
        if (!columnExists("score_percent")) {
            jdbc.execute("ALTER TABLE test_results ADD COLUMN score_percent REAL");
        }
        if (columnExists("points")) {
            convertLegacyPoints();
        }

        jdbc.update("INSERT INTO data_migrations (name, applied_at) VALUES (?, datetime('now'))", MIGRATION_NAME);
    }

    private boolean columnExists(String column) {
        List<Map<String, Object>> cols = jdbc.queryForList("PRAGMA table_info(test_results)");
        return cols.stream().anyMatch(c -> column.equalsIgnoreCase(String.valueOf(c.get("name"))));
    }

    private void convertLegacyPoints() {
        List<Map<String, Object>> rows = jdbc.queryForList("""
                SELECT tr.id AS id, tr.points AS points, t.running_number AS running_number
                FROM test_results tr
                JOIN test_registrations reg ON reg.id = tr.test_registration_id
                JOIN tests t ON t.id = reg.test_id
                WHERE tr.points IS NOT NULL
                """);
        int converted = 0;
        for (Map<String, Object> row : rows) {
            long id = ((Number) row.get("id")).longValue();
            double points = ((Number) row.get("points")).doubleValue();
            int testNumber = ((Number) row.get("running_number")).intValue();

            Integer divisor = divisorFor(testNumber);
            double percent;
            if (divisor == null) {
                // No known scale for this test number: store the value unconverted
                // and flag the row for review by hand.
                percent = points;
                log.warn("Test result {}: test number {} has no known points scale; "
                        + "value {} left unconverted — review by hand.", id, testNumber, points);
            } else {
                percent = points / divisor * 100.0;
                if (percent < 0.0 || percent > 100.0) {
                    // Deliberately not clamped: an out-of-range result is evidence of
                    // a data-quality problem and must stay visible.
                    log.warn("Test result {}: {} points on test {} (divisor {}) converts to {}%, "
                            + "outside 0-100 — review by hand.", id, points, testNumber, divisor, percent);
                }
            }
            jdbc.update("UPDATE test_results SET score_percent = ? WHERE id = ?", percent, id);
            converted++;
        }
        if (converted > 0) {
            log.info("Migrated {} test result(s) from points to percentage.", converted);
        }
    }

    private static Integer divisorFor(int testNumber) {
        return switch (testNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }
}
