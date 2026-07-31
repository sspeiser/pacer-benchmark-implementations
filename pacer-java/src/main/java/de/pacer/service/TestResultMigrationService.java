package de.pacer.service;

import jakarta.annotation.PostConstruct;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.ResultSet;
import java.util.HashMap;
import java.util.Map;

/**
 * One-time migration: converts historical test result "points" to percentage "score".
 * Runs on application startup and is idempotent.
 */
@Service
public class TestResultMigrationService {

    private final JdbcTemplate jdbcTemplate;

    // Divisor per test running number: tests 1,2,4,5 → 60; tests 3,6 → 30.
    private static final Map<Integer, Integer> DIVISORS = new HashMap<>();
    static {
        DIVISORS.put(1, 60);
        DIVISORS.put(2, 60);
        DIVISORS.put(3, 30);
        DIVISORS.put(4, 60);
        DIVISORS.put(5, 60);
        DIVISORS.put(6, 30);
    }

    public TestResultMigrationService(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @PostConstruct
    void migrate() {
        ensureScoreColumn();
        convertPointsToPercentage();
    }

    private boolean scoreColumnExists() {
        try (Connection conn = jdbcTemplate.getDataSource().getConnection()) {
            DatabaseMetaData meta = conn.getMetaData();
            try (ResultSet rs = meta.getColumns(conn.getCatalog(), null, "test_results", "score")) {
                return rs.next();
            }
        } catch (Exception e) {
            return false;
        }
    }

    private void ensureScoreColumn() {
        if (scoreColumnExists()) {
            return;
        }
        jdbcTemplate.execute("ALTER TABLE test_results ADD COLUMN score REAL");
    }

    private void convertPointsToPercentage() {
        // Convert old points → percentage for rows that haven't been converted yet.
        // Uses the test's running number to determine the divisor.
        // Tests outside 1-6 are left unconverted per spec §4.
        jdbcTemplate.update(
            "UPDATE test_results SET score = points * 100.0 / CASE t.running_number " +
                "WHEN 1 THEN 60 WHEN 2 THEN 60 WHEN 3 THEN 30 " +
                "WHEN 4 THEN 60 WHEN 5 THEN 60 WHEN 6 THEN 30 END " +
                "FROM test_registrations AS reg JOIN tests AS t ON t.id = reg.test_id " +
                "WHERE test_results.test_registration_id = reg.id " +
                "AND test_results.points IS NOT NULL AND test_results.score IS NULL " +
                "AND t.running_number BETWEEN 1 AND 6"
        );
    }
}
