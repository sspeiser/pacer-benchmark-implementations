package de.pacer.migration;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.CommandLineRunner;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;

import javax.sql.DataSource;
import java.util.List;
import java.util.Map;

/**
 * Migrates test-result scores from unscaled "points" to percentage (0-100) on application startup.
 *
 * <p>Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30.  The divisor is looked up via the
 * test's {@code runningNumber} (its position within the course).  Rows whose test falls outside
 * 1-6 are left unconverted and logged for manual review.</p>
 */
@Component
@Order(1) // runs first among CommandLineRunners
class TestResultMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigration.class);

    private static final Map<Integer, Integer> DIVISORS = Map.of(
            1, 60, 2, 60,
            3, 30,
            4, 60, 5, 60,
            6, 30
    );

    private final de.pacer.repository.TestRepository testRepo;
    private DataSource dataSource;

    TestResultMigration(de.pacer.repository.TestRepository testRepo) {
        this.testRepo = testRepo;
    }

    @Autowired
    void setDataSource(DataSource dataSource) { this.dataSource = dataSource; }

    @Override
    public void run(String... args) {
        int migrated = 0, skipped = 0;

        List<RowData> rows;
        try (java.sql.Connection conn = dataSource.getConnection();
             java.sql.Statement stmt = conn.createStatement();
             java.sql.ResultSet rs = stmt.executeQuery(
                     "SELECT tr.id, tr.points, reg.test_id, t.running_number " +
                     "FROM test_results tr " +
                     "JOIN test_registrations reg ON tr.test_registration_id = reg.id " +
                     "JOIN tests t ON reg.test_id = t.id " +
                     "WHERE tr.percentage IS NULL AND tr.points IS NOT NULL")) {

            rows = new java.util.ArrayList<>();
            while (rs.next()) {
                Long resultId = rs.getLong(1);
                Integer pointsVal = rs.getInt(2);
                if (rs.wasNull()) pointsVal = null;
                int runNum = rs.getInt(4);

                if (pointsVal == null) continue;

                Integer divisor = DIVISORS.get(runNum);
                if (divisor == null) {
                    log.warn("Row id={}: test runningNumber={} has no known scale, "
                            + "leaving points={} unconverted", resultId, runNum, pointsVal);
                    skipped++;
                    continue;
                }

                double pct = pointsVal / (double) divisor * 100.0;
                rows.add(new RowData(resultId, pct));
                migrated++;
            }
        } catch (java.sql.SQLException e) {
            log.error("Migration query failed: {}", e.getMessage(), e);
            return;
        }

        if (!rows.isEmpty()) {
            try (java.sql.Connection conn = dataSource.getConnection();
                 java.sql.PreparedStatement ps = conn.prepareStatement(
                         "UPDATE test_results SET percentage = ? WHERE id = ?")) {
                for (RowData row : rows) {
                    ps.setDouble(1, row.pct);
                    ps.setLong(2, row.id);
                    ps.addBatch();
                }
                ps.executeBatch();
            } catch (java.sql.SQLException e) {
                log.error("Migration update failed: {}", e.getMessage(), e);
                return;
            }
        }

        log.info("Test-result migration complete: {} converted, {} skipped.", migrated, skipped);
    }

    private record RowData(Long id, double pct) {}
}
