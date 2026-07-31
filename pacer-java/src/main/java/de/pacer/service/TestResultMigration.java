package de.pacer.service;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Map;

/**
 * One-time migration: converts test result scores from raw points to percentage.
 * Runs on application startup and is idempotent (safe to run multiple times).
 *
 * Divisor map by test running_number:
 *   Tests 1, 2, 4, 5 → divisor 60
 *   Tests 3, 6        → divisor 30
 *
 * Results with unknown test numbers are skipped with a warning.
 */
@Component
public class TestResultMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigration.class);

    /** Divisor for each test running_number (1-indexed position within the course). */
    private static final Map<Integer, Double> DIVISORS = Map.of(
            1, 60.0, 2, 60.0, 3, 30.0, 4, 60.0, 5, 60.0, 6, 30.0
    );

    @PersistenceContext
    private EntityManager em;

    @Override
    @Transactional
    public void run(String... args) {
        migratePointsToPercentage();
    }

    /**
     * Converts existing raw points to percentage values.
     * Only processes rows where score_percentage is NULL (not yet migrated).
     */
    void migratePointsToPercentage() {
        // Step 1: Query all test results that need migration.
        // The "points" column may not exist on a fresh database, so wrap in try-catch.
        List<Object[]> rows;
        try {
            @SuppressWarnings("unchecked")
            List<Object[]> result = em.createNativeQuery(
                    "SELECT tr.id, t.running_number, tr.points " +
                            "FROM test_results tr " +
                            "JOIN test_registrations tre ON tr.test_registration_id = tre.id " +
                            "JOIN tests t ON tre.test_id = t.id " +
                            "WHERE tr.points IS NOT NULL AND tr.score_percentage IS NULL")
                    .getResultList();
            rows = result;
        } catch (Exception e) {
            // Column 'points' doesn't exist → nothing to migrate
            log.info("No 'points' column found in test_results — migration not needed.");
            return;
        }

        if (rows.isEmpty()) {
            log.info("All existing test results already migrated or empty — skipping conversion.");
            return;
        }

        log.info("Migrating {} test result(s) from points to percentage...", rows.size());

        int converted = 0;
        int skipped = 0;
        for (Object[] row : rows) {
            Long id = ((Number) row[0]).longValue();
            Integer runningNumber = ((Number) row[1]).intValue();
            Double points = ((Number) row[2]).doubleValue();

            Double divisor = DIVISORS.get(runningNumber);
            if (divisor == null) {
                log.warn("Skipping test result id={} — test running_number={} has no known scale; " +
                                "raw value was {}", id, runningNumber, points);
                skipped++;
                continue;
            }

            double percentage = points * 100.0 / divisor;

            // Update this single row
            em.createNativeQuery(
                    "UPDATE test_results SET score_percentage = " + percentage + " WHERE id = " + id)
                    .executeUpdate();

            if (percentage < 0 || percentage > 100) {
                log.warn("Converted score out of 0-100 range: test result id={}, " +
                                "test running_number={}, raw points={}, percentage={}",
                        id, runningNumber, points, percentage);
            }

            converted++;
        }

        log.info("Test result migration complete: {} converted, {} skipped (unknown scale).",
                converted, skipped);
    }
}
