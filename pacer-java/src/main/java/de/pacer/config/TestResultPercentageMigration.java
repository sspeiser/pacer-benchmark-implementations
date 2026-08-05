package de.pacer.config;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.sql.ResultSet;
import java.util.List;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * Converts the legacy test_results.points column once.  The old column is left
 * in place deliberately: SQLite cannot safely drop it during a schema update,
 * and retaining it makes the original value available for manual review.
 */
@Component
public class TestResultPercentageMigration implements ApplicationRunner {
    private static final String MIGRATION = "test-result-points-to-percentage-v1";

    private final JdbcTemplate jdbc;

    public TestResultPercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        jdbc.execute("CREATE TABLE IF NOT EXISTS application_migrations "
                + "(name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)");
        Integer alreadyApplied = jdbc.queryForObject(
                "SELECT COUNT(*) FROM application_migrations WHERE name = ?", Integer.class, MIGRATION);
        if (alreadyApplied != null && alreadyApplied > 0) {
            return;
        }
        boolean hasLegacyPointsColumn = jdbc.queryForList("PRAGMA table_info(test_results)").stream()
                .anyMatch(column -> "points".equals(column.get("name")));
        if (!hasLegacyPointsColumn) {
            jdbc.update("INSERT INTO application_migrations (name) VALUES (?)", MIGRATION);
            return;
        }

        List<LegacyResult> results = jdbc.query("""
                SELECT r.id, r.points, t.running_number
                FROM test_results r
                JOIN test_registrations tr ON tr.id = r.test_registration_id
                JOIN tests t ON t.id = tr.test_id
                WHERE r.points IS NOT NULL
                """, (ResultSet rs, int rowNum) -> new LegacyResult(
                rs.getLong("id"), rs.getBigDecimal("points"), rs.getInt("running_number")));

        for (LegacyResult result : results) {
            int divisor = divisorFor(result.testNumber());
            if (divisor == 0) {
                System.err.printf("Test-result percentage migration: result %d has unknown test number %d; left unconverted.%n",
                        result.id(), result.testNumber());
                continue;
            }
            BigDecimal percentage = result.points()
                    .multiply(BigDecimal.valueOf(100))
                    .divide(BigDecimal.valueOf(divisor), 4, RoundingMode.HALF_UP);
            jdbc.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, result.id());
            if (percentage.compareTo(BigDecimal.ZERO) < 0 || percentage.compareTo(BigDecimal.valueOf(100)) > 0) {
                System.err.printf("Test-result percentage migration: result %d converted to %s%% (outside 0-100); review required.%n",
                        result.id(), percentage.stripTrailingZeros().toPlainString());
            }
        }

        jdbc.update("INSERT INTO application_migrations (name) VALUES (?)", MIGRATION);
    }

    private int divisorFor(int testNumber) {
        return switch (testNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> 0;
        };
    }

    private record LegacyResult(long id, BigDecimal points, int testNumber) {}
}
