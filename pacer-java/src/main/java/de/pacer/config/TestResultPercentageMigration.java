package de.pacer.config;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.List;
import java.util.Map;

/** Converts the legacy test_results.points values once, after Hibernate has added percentage. */
@Component
public class TestResultPercentageMigration implements ApplicationRunner {
    private static final String MIGRATION = "test_results_points_to_percentage_v1";

    private final JdbcTemplate jdbc;

    public TestResultPercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        jdbc.execute("CREATE TABLE IF NOT EXISTS application_migrations (name TEXT PRIMARY KEY)");
        Integer alreadyApplied = jdbc.queryForObject(
                "SELECT COUNT(*) FROM application_migrations WHERE name = ?", Integer.class, MIGRATION);
        if (alreadyApplied != null && alreadyApplied > 0) return;

        // A new installation has no legacy column to convert.
        List<Map<String, Object>> columns = jdbc.queryForList("PRAGMA table_info(test_results)");
        boolean hasLegacyPoints = columns.stream().anyMatch(column -> "points".equals(column.get("name")));
        if (hasLegacyPoints) {
            List<Map<String, Object>> results = jdbc.queryForList("""
                    SELECT r.id AS result_id, r.points AS points, t.running_number AS test_number
                    FROM test_results r
                    JOIN test_registrations tr ON tr.id = r.test_registration_id
                    JOIN tests t ON t.id = tr.test_id
                    WHERE r.points IS NOT NULL
                    """);
            for (Map<String, Object> result : results) {
                long resultId = ((Number) result.get("result_id")).longValue();
                int testNumber = ((Number) result.get("test_number")).intValue();
                Integer divisor = divisorFor(testNumber);
                if (divisor == null) {
                    System.err.printf("WARNING: test result %d has legacy points for unknown test number %d; not converted.%n",
                            resultId, testNumber);
                    continue;
                }

                BigDecimal points = new BigDecimal(result.get("points").toString());
                BigDecimal percentage = points.multiply(BigDecimal.valueOf(100))
                        .divide(BigDecimal.valueOf(divisor), 2, RoundingMode.HALF_UP);
                jdbc.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, resultId);
                if (percentage.compareTo(BigDecimal.ZERO) < 0 || percentage.compareTo(BigDecimal.valueOf(100)) > 0) {
                    System.err.printf("WARNING: test result %d converted to out-of-range percentage %s; review its legacy score.%n",
                            resultId, percentage.toPlainString());
                }
            }
        }

        jdbc.update("INSERT INTO application_migrations (name) VALUES (?)", MIGRATION);
    }

    private Integer divisorFor(int testNumber) {
        return switch (testNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }
}
