package de.pacer.migration;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time, idempotent migration: converts legacy unscaled "points" scores on
 * test_results into a 0-100 percentage, using the scale implied by the test's
 * position in the course (tests 3 and 6 were out of 30; the others out of 60).
 *
 * Runs on every application startup; once a row has been converted its legacy
 * points value is cleared, so a second run is a no-op.
 */
@Component
public class PointsToPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(PointsToPercentageMigration.class);

    private final JdbcTemplate jdbc;

    public PointsToPercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        Integer pointsColumns = jdbc.queryForObject(
                "SELECT count(*) FROM pragma_table_info('test_results') WHERE name = 'points'",
                Integer.class);
        if (pointsColumns == null || pointsColumns == 0) {
            return; // no legacy points column — nothing to migrate
        }

        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT tr.id AS result_id, tr.points AS points, t.running_number AS running_number, " +
                "u.email AS email, t.title AS test_title " +
                "FROM test_results tr " +
                "JOIN test_registrations reg ON reg.id = tr.test_registration_id " +
                "JOIN tests t ON t.id = reg.test_id " +
                "JOIN users u ON u.id = reg.user_id " +
                "WHERE tr.points IS NOT NULL AND tr.percentage IS NULL");

        if (rows.isEmpty()) {
            return; // already migrated
        }

        int converted = 0;
        int skipped = 0;
        for (Map<String, Object> row : rows) {
            Object id = row.get("result_id");
            int points = ((Number) row.get("points")).intValue();
            int testNumber = ((Number) row.get("running_number")).intValue();
            String email = String.valueOf(row.get("email"));
            String testTitle = String.valueOf(row.get("test_title"));

            if (testNumber < 1 || testNumber > 6) {
                skipped++;
                log.warn("PointsToPercentage: test result id={} ({} for test {} \"{}\") has points={}" +
                         " but test number {} is outside 1-6; no known scale, left unconverted for manual review.",
                        id, email, testNumber, testTitle, points, testNumber);
                continue;
            }

            int divisor = (testNumber == 3 || testNumber == 6) ? 30 : 60;
            double percentage = points / (double) divisor * 100.0;
            if (percentage < 0.0 || percentage > 100.0) {
                log.warn("PointsToPercentage: test result id={} ({} for test {} \"{}\") has points={} which " +
                         "converts to {}%, outside 0-100; storing the unclamped value for manual review.",
                        id, email, testNumber, testTitle, points, percentage);
            }
            jdbc.update("UPDATE test_results SET percentage = ?, points = NULL WHERE id = ?", percentage, id);
            converted++;
        }

        log.info("PointsToPercentage: converted {} test result(s) from points to percentage; " +
                "{} test result(s) left unconverted for manual review (see warnings above).",
                converted, skipped);
    }
}
