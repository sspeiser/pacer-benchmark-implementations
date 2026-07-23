package de.pacer.config;

import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.SQLException;
import java.util.List;
import java.util.Map;

@Component
public class DataMigration {

    private final JdbcTemplate jdbcTemplate;

    public DataMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @EventListener(ApplicationReadyEvent.class)
    @Transactional
    public void migratePointsToPercentage() {
        try {
            if (!columnExists("test_results", "points")) {
                return;
            }

            if (columnExists("test_results", "percentage_migrated")) {
                return;
            }

            List<Map<String, Object>> results = jdbcTemplate.queryForList(
                    "SELECT tr.id, tr.points, t.running_number " +
                    "FROM test_results tr " +
                    "JOIN test_registrations treg ON tr.test_registration_id = treg.id " +
                    "JOIN tests t ON treg.test_id = t.id " +
                    "WHERE tr.points IS NOT NULL"
            );

            int migratedCount = 0;
            int unconvertedCount = 0;

            for (Map<String, Object> row : results) {
                Long resultId = ((Number) row.get("id")).longValue();
                Integer points = ((Number) row.get("points")).intValue();
                Integer testNumber = ((Number) row.get("running_number")).intValue();

                Integer divisor = getDivisor(testNumber);

                if (divisor != null) {
                    double percentage = (double) points / divisor * 100;

                    jdbcTemplate.update(
                            "UPDATE test_results SET percentage = ? WHERE id = ?",
                            percentage, resultId
                    );
                    migratedCount++;

                    if (percentage < 0 || percentage > 100) {
                        System.err.println("WARNING: Test result " + resultId + " (test #" + testNumber +
                                ") converted to " + percentage + "% (outside 0-100). Original points: " + points +
                                ". This score was never on its test's scale. Review and correct manually.");
                    }
                } else {
                    System.err.println("WARNING: Test result " + resultId + " (test #" + testNumber +
                            ") has unknown test number (outside 1-6). Cannot determine divisor. Keeping points unconverted: " + points +
                            ". Review and assign a percentage manually.");
                    unconvertedCount++;
                }
            }

            // Mark migration as done using a flag
            try {
                jdbcTemplate.update("ALTER TABLE test_results ADD COLUMN percentage_migrated INTEGER DEFAULT 1");
            } catch (Exception e) {
                // Column might already exist from a previous run, ignore
            }

            if (migratedCount > 0 || unconvertedCount > 0) {
                System.out.println("Migrated " + migratedCount + " test results to percentages. " +
                        unconvertedCount + " results were unconverted (see warnings above).");
            }
        } catch (Exception e) {
            System.err.println("Error during data migration: " + e.getMessage());
            e.printStackTrace();
            throw new RuntimeException(e);
        }
    }

    private Integer getDivisor(int testNumber) {
        return switch (testNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }

    private boolean columnExists(String tableName, String columnName) throws SQLException {
        Connection connection = jdbcTemplate.getDataSource().getConnection();
        try {
            DatabaseMetaData metaData = connection.getMetaData();
            try (var resultSet = metaData.getColumns(null, null, tableName, columnName)) {
                return resultSet.next();
            }
        } finally {
            connection.close();
        }
    }
}
