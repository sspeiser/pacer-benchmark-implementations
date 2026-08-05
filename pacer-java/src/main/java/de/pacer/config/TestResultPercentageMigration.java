package de.pacer.config;

import org.springframework.boot.CommandLineRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.JdbcTemplate;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.List;
import java.util.Map;

/**
 * Converts the old, test-specific {@code test_results.points} values once.  The
 * old column is deliberately retained: it both makes this safe for existing
 * SQLite databases and provides the original value for manual review.
 */
@Configuration
public class TestResultPercentageMigration {
    private static final String MIGRATION = "test-result-points-to-percentage-v1";

    @Bean
    CommandLineRunner migrateTestResultPoints(JdbcTemplate jdbc) {
        return args -> {
            jdbc.execute("CREATE TABLE IF NOT EXISTS pacer_migrations (name TEXT PRIMARY KEY)");
            Integer alreadyApplied = jdbc.queryForObject(
                    "SELECT COUNT(*) FROM pacer_migrations WHERE name = ?", Integer.class, MIGRATION);
            if (alreadyApplied != null && alreadyApplied > 0) return;

            List<Map<String, Object>> oldResults = jdbc.queryForList("""
                    SELECT tr.id, tr.points, t.running_number
                    FROM test_results tr
                    JOIN test_registrations registration ON registration.id = tr.test_registration_id
                    JOIN tests t ON t.id = registration.test_id
                    WHERE tr.points IS NOT NULL
                    """);
            for (Map<String, Object> row : oldResults) {
                long id = ((Number) row.get("id")).longValue();
                int number = ((Number) row.get("running_number")).intValue();
                Integer divisor = divisorFor(number);
                if (divisor == null) {
                    System.err.printf("WARNING: test result %d was not converted: test number %d has no known scale.%n", id, number);
                    continue;
                }

                BigDecimal points = new BigDecimal(row.get("points").toString());
                BigDecimal percentage = points.multiply(BigDecimal.valueOf(100))
                        .divide(BigDecimal.valueOf(divisor), 10, RoundingMode.HALF_UP)
                        .stripTrailingZeros();
                jdbc.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, id);
                if (percentage.compareTo(BigDecimal.ZERO) < 0 || percentage.compareTo(BigDecimal.valueOf(100)) > 0) {
                    System.err.printf("WARNING: test result %d converted to out-of-range percentage %s; review original score.%n",
                            id, percentage.toPlainString());
                }
            }
            jdbc.update("INSERT INTO pacer_migrations (name) VALUES (?)", MIGRATION);
        };
    }

    private Integer divisorFor(int testNumber) {
        return switch (testNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }
}
