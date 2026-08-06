package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;

import javax.sql.DataSource;
import java.sql.*;
import java.util.ArrayList;
import java.util.List;

/**
 * One-time migration: converts test_results.points (integer, historical score out of unknown scale)
 * to test_results.score (double percentage 0-100). Runs on every startup after schema update.
 */
@Component
public class TestScoreMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(TestScoreMigration.class);

    private static final int[] SCALE_BY_TEST_NUMBER = new int[7];
    static {
        SCALE_BY_TEST_NUMBER[1] = 60;
        SCALE_BY_TEST_NUMBER[2] = 60;
        SCALE_BY_TEST_NUMBER[3] = 30;
        SCALE_BY_TEST_NUMBER[4] = 60;
        SCALE_BY_TEST_NUMBER[5] = 60;
        SCALE_BY_TEST_NUMBER[6] = 30;
    }

    private static final String MIGRATION_MARKER_TABLE = "pacer_meta";
    private static final String MIGRATION_MARKER_KEY = "_test_score_migration_v1";

    private final DataSource dataSource;

    TestScoreMigration(DataSource dataSource) {
        this.dataSource = dataSource;
    }

    @Override
    public void run(String... args) throws Exception {
        log.info("Running test score migration (points --> percentage)...");

        try (Connection cx = dataSource.getConnection()) {
            if (migrationAlreadyDone(cx)) {
                log.info("Test score migration marker present -- skipping.");
                return;
            }

            addScoreColumnIfAbsent(cx);

            List<Row> rows = getRowsWithPointsAndRunningNumber(cx);

            int migrated = 0;
            List<String> warnings = new ArrayList<>();

            for (Row row : rows) {
                Integer points = row.points;          // may be null, use wasNull() to detect
                if (points == null) continue;         // never graded --> leave blank

                int runningNr = row.runningNumber;
                int scale     = SCALE_BY_TEST_NUMBER[runningNr];

                if (scale == 0) {
                    warnings.add(String.format("Result ID %d: test running_number=%d has no known scale -- leaving unconverted.", row.id, runningNr));
                    continue;
                }

                double pct         = points * 100.0 / scale;
                cx.createStatement().executeUpdate(
                        "UPDATE test_results SET score = " + pct + " WHERE id = " + row.id);

                if (pct < 0 || pct > 100) {
                    warnings.add(String.format("Result ID %d: converted to %.2f%% -- outside [0,100]. Original data may be corrupt.", row.id, pct));
                }

                migrated++;
            }

            if (!warnings.isEmpty()) {
                log.warn("{} row(s) had migration issues:", warnings.size());
                for (String w : warnings) {
                    log.warn("  --> {}", w);
                }
            }

            writeMarker(cx);
            log.info("Test score migration complete. Rows migrated: {}.", migrated);
        }
    }

    private boolean migrationAlreadyDone(Connection cx) throws SQLException {
        try (Statement s = cx.createStatement();
             ResultSet rs = s.executeQuery("SELECT COUNT(*) FROM " + MIGRATION_MARKER_TABLE + " WHERE key = '" + MIGRATION_MARKER_KEY + "'")) {
            if (rs.next()) return rs.getInt(1) > 0;
        } catch (SQLException e) {
            log.debug("Migration marker table not found: {}", e.getMessage());
            return false;
        }
        return false;
    }

    private void writeMarker(Connection cx) throws SQLException {
        try {
            createMarkerTableIfAbsent(cx);
            try (Statement s = cx.createStatement()) {
                s.executeUpdate("INSERT INTO " + MIGRATION_MARKER_TABLE + "(key, value) VALUES ('" + MIGRATION_MARKER_KEY + "', 'done')");
            }
        } catch (SQLException e) {
            log.debug("Migration marker not written: {}", e.getMessage());
        }
    }

    private void createMarkerTableIfAbsent(Connection cx) throws SQLException {
        try (Statement s = cx.createStatement()) {
            s.execute("CREATE TABLE IF NOT EXISTS " + MIGRATION_MARKER_TABLE + "(key TEXT PRIMARY KEY, value TEXT)");
        }
    }

    private List<Row> getRowsWithPointsAndRunningNumber(Connection cx) throws Exception {
        addScoreColumnIfAbsent(cx);
        String sql = "SELECT tr.id, tr.points, t.running_number  " +
                     "FROM test_results tr                          " +
                     "JOIN test_registrations reg ON reg.id = tr.test_registration_id   " +
                     "JOIN tests t ON t.id = reg.test_id";
        List<Row> result = new ArrayList<>();
        try (Statement s = cx.createStatement();
             ResultSet rs = s.executeQuery(sql)) {
            while (rs.next()) {
                long rid     = rs.getLong(1);
                int ptsRaw   = rs.getInt(2);
                boolean ptsWasNull = rs.wasNull();
                Integer points = ptsWasNull ? null : ptsRaw;
                result.add(new Row(rid, points, rs.getInt(3)));
            }
        }
        return result;
    }

    private void addScoreColumnIfAbsent(Connection cx) throws Exception {
        try (ResultSet rs = cx.getMetaData().getColumns(null, null, "test_results", "score")) {
            if (rs.next()) return;  // column already exists
        } catch (Exception e) {
            log.debug("Could not query columns: {}", e.getMessage());
        }
        try (Statement s = cx.createStatement()) {
            s.execute("ALTER TABLE test_results ADD COLUMN score REAL");
            log.info("Added 'score' column to test_results.");
        } catch (SQLException e) {
            if (!e.getMessage().contains("duplicate")) {
                log.warn("Could not add score column: {}", e.getMessage());
            }
        }
    }

    private record Row(long id, Integer points, int runningNumber) {}
}
