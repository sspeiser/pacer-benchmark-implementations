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
 * One-time migration of legacy test-result scores ("points") to percentages.
 *
 * Test results used to store a raw points integer whose scale was implied by the
 * test's position within its course (tests 1, 2, 4, 5 were graded out of 60 points;
 * tests 3 and 6 out of 30). Scores are now stored directly as a 0-100 percentage.
 *
 * On startup, if the legacy {@code points} column still exists, every non-null value is
 * converted via {@code points / divisor * 100}, where the divisor is looked up from the
 * result's test running number (reached via its registration's test). Rows whose test
 * number is not in the known 1-6 range have no known scale and are left untouched (with
 * a warning naming the row) for manual review; the same warning is emitted when a
 * conversion lands outside 0-100, which means the score was never recorded against the
 * claimed scale — it is stored as computed, not clamped. The legacy column is dropped
 * only once nothing is left unconverted.
 *
 * Idempotent: converted rows have their points nulled (or the column is dropped), so a
 * second run has nothing left to convert.
 */
@Component
public class ScorePercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(ScorePercentageMigration.class);

    private final JdbcTemplate jdbc;

    public ScorePercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        migrate();
    }

    void migrate() {
        if (!tableHasColumn("points")) {
            return;
        }
        if (!tableHasColumn("percentage")) {
            jdbc.execute("ALTER TABLE test_results ADD COLUMN percentage double");
        }

        List<Map<String, Object>> rows = jdbc.queryForList("""
                SELECT tr.id AS id, tr.points AS points, t.running_number AS test_number
                FROM test_results tr
                JOIN test_registrations treg ON treg.id = tr.test_registration_id
                JOIN tests t ON t.id = treg.test_id
                WHERE tr.points IS NOT NULL
                """);

        int converted = 0;
        for (Map<String, Object> row : rows) {
            long id = ((Number) row.get("id")).longValue();
            int points = ((Number) row.get("points")).intValue();
            int testNumber = ((Number) row.get("test_number")).intValue();

            Double divisor = divisorForTestNumber(testNumber);
            if (divisor == null) {
                log.warn("Score migration: test result id={} (test #{}) has {} pts but test #{} is outside the known 1-6 range, so it has no known scale. Left unconverted for manual review.",
                        id, testNumber, points, testNumber);
                continue;
            }

            double percentage = points / divisor * 100.0;
            if (percentage < 0.0 || percentage > 100.0) {
                log.warn("Score migration: test result id={} (test #{}) converts to {}% which is outside 0-100. The score was probably never recorded against the claimed scale; storing as-is for review.",
                        id, testNumber, percentage);
            }
            jdbc.update("UPDATE test_results SET percentage = ?, points = NULL WHERE id = ?", percentage, id);
            converted++;
        }

        Integer remaining = jdbc.queryForObject(
                "SELECT COUNT(*) FROM test_results WHERE points IS NOT NULL", Integer.class);
        if (remaining == null || remaining == 0) {
            jdbc.execute("ALTER TABLE test_results DROP COLUMN points");
            log.info("Score migration complete: converted {} test result(s) to percentages; dropped the legacy points column.", converted);
        } else {
            log.warn("Score migration complete: converted {} test result(s) to percentages. {} result(s) remain unconverted; kept the legacy points column for manual review.",
                    converted, remaining);
        }
    }

    private boolean tableHasColumn(String column) {
        List<Map<String, Object>> columns = jdbc.queryForList("PRAGMA table_info(test_results)");
        return columns.stream().anyMatch(c -> column.equals(c.get("name")));
    }

    private Double divisorForTestNumber(int testNumber) {
        return switch (testNumber) {
            case 1, 2, 4, 5 -> 60.0;
            case 3, 6 -> 30.0;
            default -> null;
        };
    }
}
