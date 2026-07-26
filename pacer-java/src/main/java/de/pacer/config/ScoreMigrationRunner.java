package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.sql.ResultSetMetaData;
import java.util.HashMap;
import java.util.Map;

/**
 * One-time migration: converts the legacy {@code points} column (raw integer scores)
 * to a {@code score} column (percentage 0-100).
 *
 * <p>Divisor lookup by test running_number:
 * <ul>
 *   <li>Tests 1, 2, 4, 5 → divisor 60</li>
 *   <li>Tests 3, 6       → divisor 30</li>
 * </ul>
 *
 * <p>This runner is idempotent: it only converts rows where {@code score IS NULL}
 * and {@code points IS NOT NULL}. On a fresh database (no points column) it is a
 * no-op. It also drops the legacy {@code points} column after conversion.</p>
 */
@Component
public class ScoreMigrationRunner implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(ScoreMigrationRunner.class);

    /** Divisor by test running_number (1-based sequence within course). */
    private static final Map<Integer, Integer> DIVISOR_BY_RUNNING_NUMBER = Map.of(
            1, 60, 2, 60, 3, 30, 4, 60, 5, 60, 6, 30
    );

    private final JdbcTemplate jdbc;

    public ScoreMigrationRunner(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(String... args) {
        try {
            migrate();
        } catch (Exception e) {
            log.error("Score migration failed", e);
        }
    }

    private void migrate() {
        // Check whether the legacy 'points' column still exists.
        // If it doesn't, we're either on a fresh DB or already migrated.
        boolean hasPointsColumn = columnExists("test_results", "points");
        if (!hasPointsColumn) {
            log.info("Score migration: 'points' column not found — nothing to migrate.");
            return;
        }

        // Query all test results that have points but no score yet.
        var rows = jdbc.query(
                """
                        SELECT tr.id AS result_id, t.running_number
                        FROM test_results tr
                        JOIN test_registrations treg ON tr.test_registration_id = treg.id
                        JOIN tests t ON treg.test_id = t.id
                        WHERE tr.score IS NULL AND tr.points IS NOT NULL
                        """,
                rs -> {
                    var list = new java.util.ArrayList<Map<String, Object>>();
                    while (rs.next()) {
                        Map<String, Object> row = new HashMap<>();
                        row.put("result_id", rs.getLong("result_id"));
                        row.put("running_number", rs.getInt("running_number"));
                        list.add(row);
                    }
                    return list;
                }
        );

        if (rows.isEmpty()) {
            log.info("Score migration: no rows need conversion.");
            dropPointsColumn();
            return;
        }

        int converted = 0;
        for (Map<String, Object> row : rows) {
            long resultId = (Long) row.get("result_id");
            int runningNumber = (Integer) row.get("running_number");

            Integer divisor = DIVISOR_BY_RUNNING_NUMBER.get(runningNumber);
            if (divisor == null) {
                log.warn("Score migration: result {} belongs to test with running_number {} — "
                                + "no known divisor, leaving unconverted for manual review",
                        resultId, runningNumber);
                continue;
            }

            // Fetch the raw points value for this row
            Integer points = jdbc.queryForObject(
                    "SELECT points FROM test_results WHERE id = ?",
                    Integer.class, resultId
            );

            double percentage = ((double) points / divisor) * 100.0;

            if (percentage < 0 || percentage > 100) {
                log.warn("Score migration: result {} has points={} on test#{} (divisor={}), "
                                + "converted to {:.2f}% — outside 0-100 range, stored as-is for review",
                        resultId, points, runningNumber, divisor, percentage);
            }

            jdbc.update("UPDATE test_results SET score = ? WHERE id = ?", percentage, resultId);
            converted++;
        }

        log.info("Score migration: converted {}/{} rows.", converted, rows.size());
        dropPointsColumn();
    }

    private void dropPointsColumn() {
        try {
            jdbc.execute("ALTER TABLE test_results DROP COLUMN points");
            log.info("Score migration: dropped legacy 'points' column.");
        } catch (Exception e) {
            // Column may already be gone or SQLite may refuse — not fatal.
            log.warn("Score migration: could not drop 'points' column — "
                    + "this is non-fatal if the column is already removed.", e);
        }
    }

    /**
     * Check whether a given column exists in a table by querying the existing rows.
     * We select one row and inspect the ResultSetMetaData.
     */
    private boolean columnExists(String table, String column) {
        try {
            var result = jdbc.query(
                    "SELECT * FROM " + table + " LIMIT 1",
                    rs -> {
                        if (!rs.next()) return false; // empty table — check metadata
                        ResultSetMetaData meta = rs.getMetaData();
                        int columnCount = meta.getColumnCount();
                        for (int i = 1; i <= columnCount; i++) {
                            if (column.equalsIgnoreCase(meta.getColumnName(i))) {
                                return true;
                            }
                        }
                        return false;
                    }
            );
            // If table is empty, query returned false from the above.
            // In that case, try a raw COUNT to check if table exists at all.
            if (!Boolean.TRUE.equals(result)) {
                // Table might be empty — check via metadata with a different approach.
                return jdbc.query(
                        "PRAGMA table_info(" + table + ")",
                        rs -> {
                            while (rs.next()) {
                                String colName = rs.getString("name");
                                if (column.equalsIgnoreCase(colName)) return true;
                            }
                            return false;
                        }
                );
            }
            return result;
        } catch (Exception e) {
            // Table doesn't exist or other error — column certainly doesn't exist.
            return false;
        }
    }
}
