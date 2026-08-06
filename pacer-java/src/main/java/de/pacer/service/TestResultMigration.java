package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/** Converts the one historical points column exactly once, before the app serves requests. */
@Component
public class TestResultMigration implements ApplicationRunner {
    private static final Logger log = LoggerFactory.getLogger(TestResultMigration.class);
    private final JdbcTemplate jdbc;

    public TestResultMigration(JdbcTemplate jdbc) { this.jdbc = jdbc; }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        jdbc.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY)");
        Integer done = jdbc.queryForObject("SELECT COUNT(*) FROM schema_migrations WHERE version = 'test-results-percentage-v1'", Integer.class);
        if (done != null && done > 0) return;

        // running_number is the test's position within its course.
        jdbc.update("""
            UPDATE test_results
               SET points = points * 100.0 / (
                   SELECT CASE t.running_number WHEN 1 THEN 60 WHEN 2 THEN 60
                              WHEN 3 THEN 30 WHEN 4 THEN 60 WHEN 5 THEN 60 WHEN 6 THEN 30 END
                     FROM test_registrations r JOIN tests t ON t.id = r.test_id
                    WHERE r.id = test_results.test_registration_id)
             WHERE points IS NOT NULL
               AND (SELECT t.running_number FROM test_registrations r JOIN tests t ON t.id = r.test_id
                     WHERE r.id = test_results.test_registration_id) BETWEEN 1 AND 6
            """);

        jdbc.queryForList("""
            SELECT r.id, t.running_number, r.points
              FROM test_results r JOIN test_registrations tr ON tr.id = r.test_registration_id
              JOIN tests t ON t.id = tr.test_id
             WHERE r.points IS NOT NULL AND (t.running_number NOT BETWEEN 1 AND 6
                OR r.points < 0 OR r.points > 100)
            """).forEach(row -> log.warn("Test result migration requires review: result id {}, test number {}, value {}",
                row.get("id"), row.get("running_number"), row.get("points")));

        jdbc.update("INSERT INTO schema_migrations(version) VALUES ('test-results-percentage-v1')");
    }
}
