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
 * One-time, idempotent data migration: test results used to store a bare
 * "points" integer whose scale was tribal knowledge (tests 1, 2, 4, 5 out of
 * 60; tests 3 and 6 out of 30). This converts those values to a 0-100
 * percentage on application startup and drops the legacy column.
 *
 * Rows whose test's running number is outside 1-6 have no known scale and are
 * stored unconverted (value left as-is) with a loud warning. Rows whose
 * converted value falls outside 0-100 are NOT clamped — the formula result is
 * stored and a warning is emitted so the data-quality problem stays visible.
 */
@Component
public class PointsToPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(PointsToPercentageMigration.class);

    /** Test running number -> historical scale (points the test was out of). */
    private static final Map<Integer, Integer> DIVISORS = Map.of(
            1, 60,
            2, 60,
            3, 30,
            4, 60,
            5, 60,
            6, 30
    );

    private final JdbcTemplate jdbc;

    public PointsToPercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        List<Map<String, Object>> columns =
                jdbc.queryForList("PRAGMA table_info(test_results)");
        boolean hasPoints = columns.stream()
                .anyMatch(c -> "points".equals(c.get("name")));
        if (!hasPoints) {
            return; // already migrated (or fresh schema)
        }
        boolean hasPercentage = columns.stream()
                .anyMatch(c -> "percentage".equals(c.get("name")));
        if (!hasPercentage) {
            jdbc.execute("ALTER TABLE test_results ADD COLUMN percentage double");
        }

        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT tr.id, tr.points, t.running_number FROM test_results tr " +
                "JOIN test_registrations r ON r.id = tr.test_registration_id " +
                "LEFT JOIN tests t ON t.id = r.test_id WHERE tr.points IS NOT NULL");

        for (Map<String, Object> row : rows) {
            Long id = ((Number) row.get("id")).longValue();
            double points = ((Number) row.get("points")).doubleValue();
            Number rnRaw = (Number) row.get("running_number");
            Integer runningNumber = rnRaw != null ? rnRaw.intValue() : null;

            if (runningNumber != null && DIVISORS.containsKey(runningNumber)) {
                double percentage = points / DIVISORS.get(runningNumber) * 100.0;
                jdbc.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, id);
                if (percentage < 0 || percentage > 100) {
                    log.warn("Test result id={} was {} points on test {}: converted to {} (outside 0-100). " +
                                     "Value stored unclamped — review this row.",
                            id, points, runningNumber, percentage);
                }
            } else {
                jdbc.update("UPDATE test_results SET percentage = ? WHERE id = ?", points, id);
                log.warn("Test result id={} has test running number {} (no known scale). " +
                                 "Left unconverted (value={} stored as-is) — review this row.",
                        id, runningNumber, points);
            }
        }

        jdbc.execute("ALTER TABLE test_results DROP COLUMN points");
        log.info("Migrated test_results: points (unscaled) -> percentage (0-100).");
    }
}
