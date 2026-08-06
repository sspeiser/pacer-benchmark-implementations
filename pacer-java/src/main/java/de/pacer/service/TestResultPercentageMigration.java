package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/** Converts the one-time, historically unscaled result values to percentages. */
@Component
public class TestResultPercentageMigration implements ApplicationRunner {
    private static final Logger log = LoggerFactory.getLogger(TestResultPercentageMigration.class);
    private static final String MIGRATION = "test-results-points-to-percentage-v1";
    private final JdbcTemplate jdbc;

    public TestResultPercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        jdbc.execute("CREATE TABLE IF NOT EXISTS score_migrations (name TEXT PRIMARY KEY)");
        if (jdbc.queryForObject("SELECT COUNT(*) FROM score_migrations WHERE name = ?", Integer.class, MIGRATION) > 0) {
            return;
        }

        // ddl-auto=update creates this for new databases.  Explicitly doing it here
        // also makes the runner safe when used with a database made by an older app.
        int percentageColumn = jdbc.queryForObject(
                "SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'percentage'", Integer.class);
        if (percentageColumn == 0) {
            jdbc.execute("ALTER TABLE test_results ADD COLUMN percentage REAL");
        }
        int pointsColumn = jdbc.queryForObject(
                "SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'", Integer.class);
        if (pointsColumn > 0) {
            List<Map<String, Object>> rows = jdbc.queryForList(
                    "SELECT r.id AS result_id, r.points, t.running_number " +
                    "FROM test_results r JOIN test_registrations tr ON tr.id = r.test_registration_id " +
                    "JOIN tests t ON t.id = tr.test_id WHERE r.points IS NOT NULL");
            for (Map<String, Object> row : rows) {
                long id = ((Number) row.get("result_id")).longValue();
                int number = ((Number) row.get("running_number")).intValue();
                double points = ((Number) row.get("points")).doubleValue();
                Integer divisor = switch (number) {
                    case 1, 2, 4, 5 -> 60;
                    case 3, 6 -> 30;
                    default -> null;
                };
                if (divisor == null) {
                    log.warn("Score migration left result id {} unconverted: unknown test number {}", id, number);
                    continue;
                }
                double percentage = points / divisor * 100.0;
                if (percentage < 0 || percentage > 100) {
                    log.warn("Score migration converted result id {} to out-of-range percentage {}", id, percentage);
                }
                jdbc.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, id);
            }
        }
        jdbc.update("INSERT INTO score_migrations(name) VALUES (?)", MIGRATION);
    }
}
