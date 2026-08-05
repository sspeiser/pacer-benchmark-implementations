package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * One-time migration: converts old integer "points" values in test_results to
 * percentage (0–100) stored in the new {@code percentage_score} column.
 *
 * Divisors per test running_number:
 *   1, 2, 4, 5 → 60
 *   3, 6       → 30
 * Any other running_number is a data-quality concern — those rows are left
 * unconverted and a warning is logged.
 */
@Component
public class TestResultMigrationRunner implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigrationRunner.class);

    private final JdbcTemplate jdbc;

    public TestResultMigrationRunner(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Override
    public void run(ApplicationArguments args) {
        // Only touch rows that still have points but no percentage_score yet (idempotent).
        String sql = """
                UPDATE test_results SET percentage_score = (
                    SELECT CASE
                        WHEN t.running_number IN (1, 2, 4, 5) THEN CAST(test_results.points AS REAL) / 60.0 * 100
                        WHEN t.running_number IN (3, 6)       THEN CAST(test_results.points AS REAL) / 30.0 * 100
                        ELSE NULL
                    END
                    FROM test_registrations trg
                    JOIN tests t ON trg.test_id = t.id
                    WHERE trg.id = test_results.test_registration_id
                )
                WHERE percentage_score IS NULL AND points IS NOT NULL
                """;

        int converted = jdbc.update(sql);

        // Check for rows that were not convertible (unknown running_number).
        String warnSql = """
                SELECT tr.id as id, tr.points as pts, t.running_number as rn
                FROM test_results tr
                JOIN test_registrations trg ON tr.test_registration_id = trg.id
                JOIN tests t ON trg.test_id = t.id
                WHERE tr.percentage_score IS NULL AND tr.points IS NOT NULL
                """;

        List<Map<String, Object>> unconvertible = jdbc.queryForList(warnSql);

        // Also surfacing out-of-range percentages (converted but > 100 or < 0):
        String outOfRangeSql = """
                SELECT tr.id as id, tr.percentage_score as ps, t.running_number as rn
                FROM test_results tr
                JOIN test_registrations trg ON tr.test_registration_id = trg.id
                JOIN tests t ON trg.test_id = t.id
                WHERE tr.percentage_score IS NOT NULL
                  AND (tr.percentage_score < 0 OR tr.percentage_score > 100)
                """;

        List<Map<String, Object>> outOfRange = jdbc.queryForList(outOfRangeSql);

        if (converted > 0 || !unconvertible.isEmpty() || !outOfRange.isEmpty()) {
            log.info("Test result migration: {} converted, {} unconvertible, {} out-of-range",
                    converted, unconvertible.size(), outOfRange.size());

            // Log details of unconvertible rows
            for (Map<String, Object> row : unconvertible) {
                log.warn("Unconvertible test result: id={}, points={}, running_number={}",
                        row.get("id"), row.get("pts"), row.get("rn"));
            }
            for (Map<String, Object> row : outOfRange) {
                log.warn("Out-of-range percentage: id={}, percentage_score={}, running_number={}",
                        row.get("id"), row.get("ps"), row.get("rn"));
            }
        } else {
            log.debug("Test result migration: nothing to do.");
        }
    }
}
