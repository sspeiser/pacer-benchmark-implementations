package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.InitializingBean;
import org.springframework.context.annotation.DependsOn;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time migration of test-result scores from raw points to percentages.
 *
 * Legacy databases stored an unscaled "points" value whose scale depended on
 * the test's running number: tests 1, 2, 4 and 5 were graded out of 60 points,
 * tests 3 and 6 out of 30. Each legacy value is converted to a percentage
 * (points / scale * 100) and stored in the new "score" column.
 *
 * Runs on every startup, but only rows that still lack a score are touched, so
 * it is idempotent. Fresh databases have no "points" column and are skipped
 * entirely. Rows whose test number has no known scale, or whose conversion
 * falls outside 0-100, are stored without clamping and logged for review —
 * clamping would silently destroy the evidence that the data is wrong.
 *
 * Depends on the EntityManagerFactory so Hibernate's schema update has already
 * added the "score" column, and runs before the web server accepts requests.
 */
@Component
@DependsOn("entityManagerFactory")
public class TestScoreMigration implements InitializingBean {

    private static final Logger log = LoggerFactory.getLogger(TestScoreMigration.class);

    private final JdbcTemplate jdbc;

    public TestScoreMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void afterPropertiesSet() {
        boolean hasPointsColumn = jdbc.queryForList("PRAGMA table_info(test_results)").stream()
                .anyMatch(col -> "points".equals(col.get("name")));
        if (!hasPointsColumn) {
            return;
        }

        List<Map<String, Object>> rows = jdbc.queryForList("""
                SELECT tr.id AS id, tr.points AS points, t.running_number AS test_number
                FROM test_results tr
                JOIN test_registrations reg ON reg.id = tr.test_registration_id
                JOIN tests t ON t.id = reg.test_id
                WHERE tr.score IS NULL AND tr.points IS NOT NULL""");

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
                log.warn("Test result {}: test number {} is outside 1-6 and has no known points scale; "
                        + "value {} left unconverted — review by hand.", id, testNumber, points);
                jdbc.update("UPDATE test_results SET score = points WHERE id = ?", id);
                continue;
            }

            double percentage = points / scale * 100.0;
            if (percentage < 0 || percentage > 100) {
                log.warn("Test result {}: {} points on test {} (scale {}) converts to {}, which is outside "
                        + "0-100; stored unclamped — review by hand.", id, points, testNumber, scale, percentage);
            }
            jdbc.update("UPDATE test_results SET score = ? WHERE id = ?", percentage, id);
            converted++;
        }

        if (!rows.isEmpty()) {
            log.info("Converted {} legacy test-result points value(s) to percentages.", converted);
        }
    }
}
