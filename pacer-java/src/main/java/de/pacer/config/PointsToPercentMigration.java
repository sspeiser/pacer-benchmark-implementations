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
 * One-time conversion of legacy test-result "points" values to percentages.
 *
 * Historically, tests 1, 2, 4 and 5 were graded out of 60 points and tests 3
 * and 6 out of 30. Each existing points value is converted to a 0-100
 * percentage (points / scale * 100) and stored in the new score_percent
 * column. Runs on every startup but is idempotent: only rows that still have
 * a legacy points value and no percentage yet are touched, and the legacy
 * points column is left in place as the historical record.
 *
 * Rows whose test number falls outside 1-6 have no known scale and are left
 * unconverted; rows that convert to a value outside 0-100 are stored as-is
 * (not clamped). Both are logged for review by hand.
 */
@Component
public class PointsToPercentMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(PointsToPercentMigration.class);

    private final JdbcTemplate jdbc;

    public PointsToPercentMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        // A fresh database has no legacy points column — nothing to convert.
        boolean hasPointsColumn = !jdbc.queryForList(
                "SELECT 1 FROM pragma_table_info('test_results') WHERE name = 'points'").isEmpty();
        if (!hasPointsColumn) {
            return;
        }

        List<Map<String, Object>> rows = jdbc.queryForList("""
                SELECT tr.id AS id, tr.points AS points, t.running_number AS test_number
                FROM test_results tr
                JOIN test_registrations reg ON tr.test_registration_id = reg.id
                JOIN tests t ON reg.test_id = t.id
                WHERE tr.points IS NOT NULL AND tr.score_percent IS NULL
                """);

        int converted = 0;
        for (Map<String, Object> row : rows) {
            long id = ((Number) row.get("id")).longValue();
            double points = ((Number) row.get("points")).doubleValue();
            int testNumber = ((Number) row.get("test_number")).intValue();

            Integer scale = switch (testNumber) {
                case 1, 2, 4, 5 -> 60;
                case 3, 6 -> 30;
                default -> null;
            };
            if (scale == null) {
                log.warn("test_results row id={} belongs to test number {} (outside 1-6): "
                        + "no known scale, left unconverted — review by hand", id, testNumber);
                continue;
            }

            double percent = points / scale * 100.0;
            if (percent < 0 || percent > 100) {
                log.warn("test_results row id={}: {} points on test number {} (scale {}) converts to {}%, "
                        + "outside 0-100 — stored unclamped, review by hand",
                        id, points, testNumber, scale, percent);
            }
            jdbc.update("UPDATE test_results SET score_percent = ? WHERE id = ?", percent, id);
            converted++;
        }

        if (converted > 0) {
            log.info("Converted {} legacy test-result points value(s) to percentages", converted);
        }
    }
}
