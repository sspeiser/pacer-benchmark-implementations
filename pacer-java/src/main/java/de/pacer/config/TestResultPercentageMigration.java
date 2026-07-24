package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

import javax.sql.DataSource;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.Map;

// One-time historical migration: test_results.points (raw score, scale depended on the
// test's running_number) -> test_results.percentage (0-100, scale-independent). Runs on every
// startup; only touches rows that still hold an unconverted points value, so it is idempotent
// and safe against a database that already has percentage data.
@Component
public class TestResultPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultPercentageMigration.class);

    private static final Map<Integer, Integer> SCALE_BY_TEST_NUMBER = Map.of(
            1, 60,
            2, 60,
            3, 30,
            4, 60,
            5, 60,
            6, 30
    );

    private final DataSource dataSource;

    public TestResultPercentageMigration(DataSource dataSource) {
        this.dataSource = dataSource;
    }

    @Override
    public void run(ApplicationArguments args) throws Exception {
        try (Connection conn = dataSource.getConnection()) {
            if (!hasColumn(conn, "test_results", "points") || !hasColumn(conn, "test_results", "percentage")) {
                return;
            }
            migrate(conn);
        }
    }

    private boolean hasColumn(Connection conn, String table, String column) throws SQLException {
        try (Statement st = conn.createStatement();
             ResultSet rs = st.executeQuery("PRAGMA table_info(" + table + ")")) {
            while (rs.next()) {
                if (rs.getString("name").equalsIgnoreCase(column)) {
                    return true;
                }
            }
        }
        return false;
    }

    private void migrate(Connection conn) throws SQLException {
        String selectSql =
                "SELECT tr.id AS result_id, tr.points AS points, t.running_number AS running_number " +
                "FROM test_results tr " +
                "JOIN test_registrations reg ON reg.id = tr.test_registration_id " +
                "JOIN tests t ON t.id = reg.test_id " +
                "WHERE tr.points IS NOT NULL AND tr.percentage IS NULL";

        try (Statement st = conn.createStatement();
             ResultSet rs = st.executeQuery(selectSql);
             PreparedStatement update = conn.prepareStatement(
                     "UPDATE test_results SET percentage = ? WHERE id = ?")) {

            while (rs.next()) {
                long resultId = rs.getLong("result_id");
                double points = rs.getDouble("points");
                int runningNumber = rs.getInt("running_number");

                Integer divisor = SCALE_BY_TEST_NUMBER.get(runningNumber);
                if (divisor == null) {
                    log.warn("Skipping test_results.id={}: test running_number={} has no known point scale " +
                            "(only 1-6 are mapped). Left unconverted for manual review.", resultId, runningNumber);
                    continue;
                }

                double percentage = points / divisor * 100.0;
                if (percentage < 0 || percentage > 100) {
                    log.warn("test_results.id={} converts to {}%, which is outside 0-100 — the recorded points " +
                            "value ({}) was never on the 0-{} scale test number {} claims. Stored as-is; " +
                            "needs manual review.", resultId, percentage, points, divisor, runningNumber);
                }

                update.setDouble(1, percentage);
                update.setLong(2, resultId);
                update.executeUpdate();
            }
        }
    }
}
