package de.pacer.config;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time migration: converts legacy unscaled test-result points to a 0-100
 * percentage, using the scale that was tribal knowledge:
 * tests 1, 2, 4, 5 were out of 60 points, tests 3 and 6 out of 30.
 *
 * Safe to run on a database that already holds results in the old shape, and
 * idempotent: a schema_migrations flag records that it ran, and the conversion
 * always reads the untouched legacy "points" column, so re-running (even if the
 * flag were lost) would produce the same values.
 *
 * Results with a test number outside 1-6 are left unconverted and reported;
 * results that convert to a value outside 0-100 are stored as-is (never
 * clamped) and reported, so the data-quality problem stays visible.
 */
@Component
public class PointsToPercentageMigration implements ApplicationRunner {

    private static final String MIGRATION_NAME = "points_to_percentage_v1";

    private final JdbcTemplate jdbcTemplate;

    public PointsToPercentageMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(ApplicationArguments args) {
        jdbcTemplate.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name varchar(255) not null primary key)");
        Integer alreadyDone = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM schema_migrations WHERE name = ?", Integer.class, MIGRATION_NAME);
        if (alreadyDone != null && alreadyDone > 0) {
            return;
        }

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT tr.id AS result_id, tr.points AS points, u.email AS email, t.running_number AS running_number " +
                "FROM test_results tr " +
                "JOIN test_registrations reg ON reg.id = tr.test_registration_id " +
                "JOIN tests t ON t.id = reg.test_id " +
                "LEFT JOIN users u ON u.id = reg.user_id " +
                "WHERE tr.points IS NOT NULL");

        int converted = 0;
        for (Map<String, Object> row : rows) {
            Object resultId = row.get("result_id");
            double points = ((Number) row.get("points")).doubleValue();
            String email = (String) row.get("email");
            int runningNumber = ((Number) row.get("running_number")).intValue();

            Double divisor = divisorFor(runningNumber);
            if (divisor == null) {
                System.out.println("WARNING: test result id " + resultId + " (test number " + runningNumber +
                        ", " + points + " points, user " + email + ") was NOT converted: " +
                        "no known point scale for that test number. Review by hand.");
                continue;
            }

            double percentage = points * 100.0 / divisor;
            if (percentage < 0 || percentage > 100) {
                System.out.println("WARNING: test result id " + resultId + " (test number " + runningNumber +
                        ", " + points + " points, user " + email + ") converts to " + percentage +
                        "%, which is outside 0-100. Stored as-is; review by hand.");
            }

            jdbcTemplate.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, resultId);
            converted++;
        }

        jdbcTemplate.update("INSERT INTO schema_migrations (name) VALUES (?)", MIGRATION_NAME);
        System.out.println("Points-to-percentage migration complete: " + converted + " test result(s) converted.");
    }

    private Double divisorFor(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60.0;
            case 3, 6 -> 30.0;
            default -> null;
        };
    }
}
