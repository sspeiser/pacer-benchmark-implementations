package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

import javax.sql.DataSource;
import java.sql.*;
import java.util.Map;

/**
 * Migrates test_result.points from unscaled integer "points" to percentage (0-100).
 *
 * Divisor by test runningNumber:
 *   1→60, 2→60, 3→30, 4→60, 5→60, 6→30
 * Conversion formula: points / divisor * 100
 *
 * Runs on every startup; idempotent — detects when it has already run.
 */
@Component
public class TestResultMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigration.class);

    private static final Map<Integer, Integer> DIVISORS = Map.of(
            1, 60, 2, 60, 3, 30,
            4, 60, 5, 60, 6, 30
    );

    private final DataSource dataSource;

    public TestResultMigration(DataSource dataSource) {
        this.dataSource = dataSource;
    }

    @Override
    public void run(ApplicationArguments args) throws Exception {
        try {
            boolean migrated = migrate();
            if (migrated) {
                log.info("Migrated test results from points to percentage.");
            } else {
                log.info("No test-result migration needed.");
            }
        } catch (SQLException e) {
            // Points column may not exist yet — that's fine.
            log.info("Test result migration skipped: {}.", e.getMessage());
        }
    }

    /** Returns true if data was converted. */
    private boolean migrate() throws SQLException {
        try (Connection conn = dataSource.getConnection()) {
            // Idempotency: only convert if there are unconverted rows (points set but percentage null).
            try (Statement s = conn.createStatement();
                 ResultSet rs = s.executeQuery(
                         "SELECT COUNT(*) FROM test_results WHERE points IS NOT NULL AND percentage IS NULL")) {
                rs.next();
                if (rs.getInt(1) == 0) return false;
            }

            // Read all rows with non-null points.
            try (Statement s = conn.createStatement();
                 ResultSet rs = s.executeQuery("SELECT id, points FROM test_results WHERE points IS NOT NULL")) {

                int converted = 0, warned = 0;
                while (rs.next()) {
                    long rowId = rs.getLong(1);
                    double rawPoints = rs.getDouble(2);

                    // Walk the chain to find the test's runningNumber.
                    int runningNumber = getRunningNumber(conn, rowId);
                    Integer divisor = DIVISORS.get(runningNumber);

                    if (divisor == null) {
                        log.warn("Cannot convert result row {}: test runningNumber={} is not in known scale range 1-6. Leaving points={}.",
                                rowId, runningNumber, rawPoints);
                        warned++;
                        continue;
                    }

                    double percentage = rawPoints / divisor * 100.0;
                    try (PreparedStatement ps = conn.prepareStatement(
                            "UPDATE test_results SET percentage = ? WHERE id = ?")) {
                        ps.setDouble(1, percentage);
                        ps.setLong(2, rowId);
                        ps.executeUpdate();
                    }
                    converted++;
                }

                log.info("Converted {} test results; warned about {} unknown scale.", converted, warned);
            }

            return true;
        } catch (SQLException e) {
            log.error("Migration failed: {}", e.getMessage());
            throw e;
        }
    }

    /** Returns the runningNumber of the test linked via test_registrations → tests. */
    private int getRunningNumber(Connection conn, long resultId) throws SQLException {
        try (PreparedStatement ps = conn.prepareStatement(
                "SELECT t.running_number FROM test_results tr"
                        + " JOIN test_registrations tr2 ON tr2.id = tr.test_registration_id"
                        + " JOIN tests t ON t.id = tr2.test_id"
                        + " WHERE tr.id = ?")) {
            ps.setLong(1, resultId);
            try (ResultSet rs = ps.executeQuery()) {
                if (rs.next()) return rs.getInt("running_number");
                return -1; // orphaned row
            }
        }
    }

    /** Checks whether a column exists in the given table. */
    private boolean columnExists(Connection conn, String table, String column) throws SQLException {
        DatabaseMetaData meta = conn.getMetaData();
        try (ResultSet rs = meta.getColumns(null, null, table, column)) {
            return rs.next();
        }
    }
}
