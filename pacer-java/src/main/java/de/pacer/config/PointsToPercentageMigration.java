package de.pacer.config;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time migration: test results used to store unscaled "points" whose scale
 * was tribal knowledge (tests 1, 2, 4, 5 out of 60; tests 3 and 6 out of 30).
 * Scores are now stored and entered as a percentage (0-100), so the legacy
 * points value is converted once, using the scale of the test's running number:
 *
 *   percentage = points * 100 / divisor(runningNumber)
 *
 * The migration is idempotent: it only acts while the legacy "points" column
 * still exists, and even then only touches rows whose percentage is still null.
 * Rows whose test running number is not in 1-6 have no known scale and are left
 * unconverted (with a warning printed). Converted values outside 0-100 are kept
 * as-is (no clamping) and warned about — clamping would destroy the evidence
 * that the original data was wrong.
 */
@Component
public class PointsToPercentageMigration implements ApplicationRunner {

    private static final Map<Integer, Double> DIVISORS = Map.of(
            1, 60.0,
            2, 60.0,
            3, 30.0,
            4, 60.0,
            5, 60.0,
            6, 30.0);

    private final JdbcTemplate jdbc;

    public PointsToPercentageMigration(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        List<String> columns = columnNames("test_results");
        if (columns.isEmpty()) {
            return; // table does not exist yet
        }
        if (!columns.contains("points")) {
            return; // already migrated (or created fresh with the new column)
        }
        if (!columns.contains("percentage")) {
            jdbc.execute("ALTER TABLE test_results ADD COLUMN percentage DOUBLE");
        }

        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT r.id AS id, r.points AS points, t.running_number AS running_number " +
                "FROM test_results r " +
                "JOIN test_registrations tr ON tr.id = r.test_registration_id " +
                "JOIN tests t ON t.id = tr.test_id " +
                "WHERE r.points IS NOT NULL AND r.percentage IS NULL");

        int converted = 0;
        int unconverted = 0;
        int outOfRange = 0;
        for (Map<String, Object> row : rows) {
            Object id = row.get("id");
            double points = ((Number) row.get("points")).doubleValue();
            int runningNumber = ((Number) row.get("running_number")).intValue();

            Double divisor = DIVISORS.get(runningNumber);
            if (divisor == null) {
                System.out.println("[migration] WARNING: test result " + id +
                        " (points=" + points + ", test running number=" + runningNumber +
                        ") has no known scale and was left UNCONVERTED for manual review.");
                unconverted++;
                continue;
            }

            double percentage = points * 100.0 / divisor;
            jdbc.update("UPDATE test_results SET percentage = ? WHERE id = ?", percentage, id);
            converted++;
            if (percentage < 0 || percentage > 100) {
                System.out.println("[migration] WARNING: test result " + id +
                        " converted to " + percentage + "%, which is outside 0-100 — " +
                        "the stored score was never on the scale it claims; " +
                        "value stored as-is (no clamping) for manual review.");
                outOfRange++;
            }
        }

        System.out.println("[migration] points -> percentage: converted=" + converted +
                ", unconverted=" + unconverted + ", outOfRange=" + outOfRange +
                ", alreadyNull=" + (rows.size() > 0 && converted + unconverted == 0 ? rows.size() : 0));

        try {
            jdbc.execute("ALTER TABLE test_results DROP COLUMN points");
            System.out.println("[migration] dropped legacy 'points' column from test_results");
        } catch (Exception e) {
            System.out.println("[migration] NOTE: could not drop legacy 'points' column " +
                    "(kept, ignored by the application): " + e.getMessage());
        }
    }

    private List<String> columnNames(String table) {
        try {
            return jdbc.queryForList("SELECT name FROM pragma_table_info('" + table + "')")
                    .stream()
                    .map(m -> String.valueOf(m.get("name")))
                    .toList();
        } catch (Exception e) {
            return List.of();
        }
    }
}
