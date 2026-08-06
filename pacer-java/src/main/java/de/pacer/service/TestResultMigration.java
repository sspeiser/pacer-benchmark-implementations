package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowCallbackHandler;
import org.springframework.stereotype.Component;

/** Converts the one-time, pre-percentage test result data in an existing database. */
@Component
public class TestResultMigration implements ApplicationRunner {
    private static final Logger log = LoggerFactory.getLogger(TestResultMigration.class);
    private final JdbcTemplate jdbc;

    public TestResultMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        jdbc.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY)");
        if (jdbc.queryForObject("SELECT COUNT(*) FROM schema_migrations WHERE version = 'test-results-percentage-v1'",
                Integer.class) > 0) return;

        boolean hasPoints = hasColumn("test_results", "points");
        boolean hasPercentage = hasColumn("test_results", "percentage");
        if (!hasPercentage) {
            jdbc.execute("ALTER TABLE test_results ADD COLUMN percentage NUMERIC");
            hasPercentage = true;
        }

        // The correlated lookup deliberately follows registration -> test: running_number
        // is a property of the test, not of the result.
        if (hasPoints) {
            jdbc.update("""
                UPDATE test_results
                   SET percentage = points * 100.0 /
                       (SELECT CASE WHEN t.running_number IN (1,2,4,5) THEN 60.0
                                    WHEN t.running_number IN (3,6) THEN 30.0 END
                          FROM test_registrations r JOIN tests t ON t.id = r.test_id
                         WHERE r.id = test_results.test_registration_id)
                 WHERE points IS NOT NULL AND percentage IS NULL
                   AND (SELECT t.running_number FROM test_registrations r JOIN tests t ON t.id = r.test_id
                         WHERE r.id = test_results.test_registration_id) BETWEEN 1 AND 6
                """);

            jdbc.query("""
                SELECT tr.id, t.running_number, tr.points, tr.percentage
                  FROM test_results tr JOIN test_registrations r ON r.id = tr.test_registration_id
                  JOIN tests t ON t.id = r.test_id
                 WHERE tr.points IS NOT NULL AND (t.running_number NOT BETWEEN 1 AND 6
                    OR tr.percentage < 0 OR tr.percentage > 100)
                """, (RowCallbackHandler) rs -> log.warn("Test result {} needs manual score review (test number {}, old points {}, converted percentage {})",
                    rs.getLong("id"), rs.getInt("running_number"), rs.getObject("points"), rs.getObject("percentage")));
        }
        jdbc.update("INSERT INTO schema_migrations(version) VALUES ('test-results-percentage-v1')");
    }

    private boolean hasColumn(String table, String column) {
        return !jdbc.query("PRAGMA table_info(" + table + ")",
                (rs, row) -> rs.getString("name")).stream().noneMatch(column::equalsIgnoreCase);
    }
}
