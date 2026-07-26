package de.pacer.service;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import jakarta.persistence.Query;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import de.pacer.repository.TestResultRepository;

/**
 * One-time migration service that converts legacy "points" scores to percentage (0-100).
 *
 * Divisor table based on test sequence number (running_number):
 *   Tests 1, 2, 4, 5 → divisor 60
 *   Tests 3, 6       → divisor 30
 *
 * Runs automatically on application startup. Idempotent: if the database already has
 * percentage data (no rows with non-null legacy points), nothing happens.
 */
@Service
public class TestScoreMigrationService {

    private static final Logger log = LoggerFactory.getLogger(TestScoreMigrationService.class);

    private final TestResultRepository testResultRepository;
    @PersistenceContext
    private EntityManager entityManager;

    public TestScoreMigrationService(TestResultRepository testResultRepository) {
        this.testResultRepository = testResultRepository;
    }

    @EventListener(ApplicationReadyEvent.class)
    @Transactional
    public void migrateIfNecessary() {
        var unmigrated = testResultRepository.findUnmigratedNative();
        if (unmigrated.isEmpty()) {
            log.info("TestScoreMigration: no legacy points data found — migration not needed.");
            return;
        }

        log.info("TestScoreMigration: found {} rows with legacy points values.", unmigrated.size());

        for (Object[] row : unmigrated) {
            Long resultId = ((Number) row[0]).longValue();
            int testNumber = ((Number) row[1]).intValue();
            int points = ((Number) row[2]).intValue();

            Integer divisor = getDivisor(testNumber);

            if (divisor == null) {
                // Test number outside 1-6 — unknown scale. Leave unmigrated and warn.
                log.warn("TestScoreMigration: result {} references test #{} which has no known scale. " +
                         "Leaving unconverted for manual review.", resultId, testNumber);
                continue;
            }

            double percentage = (double) points / divisor * 100.0;

            if (percentage < 0 || percentage > 100) {
                log.warn("TestScoreMigration: result {} converts to {:.2f}% " +
                         "(points={}, test #{} divisor={}) — out of valid range.",
                        resultId, percentage, points, testNumber, divisor);
            }

            // Update score_percentage via native SQL (bypasses JPA mapping constraints)
            Query q = entityManager.createNativeQuery(
                    "UPDATE test_results SET score_percentage = :pct WHERE id = :id");
            q.setParameter("pct", percentage);
            q.setParameter("id", resultId);
            int updated = q.executeUpdate();

            if (updated == 0) {
                log.warn("TestScoreMigration: no row updated for result id {}.", resultId);
            } else {
                log.info("TestScoreMigration: result {} → {:.2f}%", resultId, percentage);
            }
        }

        // Null out legacy points column so the migration is idempotent (findUnmigratedNative
        // checks WHERE points IS NOT NULL). This way subsequent startups skip conversion.
        clearLegacyPoints();

        log.info("TestScoreMigration: complete.");
    }

    @Transactional
    void clearLegacyPoints() {
        Query q = entityManager.createNativeQuery(
                "UPDATE test_results SET points = null");
        q.executeUpdate();
    }

    /**
     * Return the divisor for a given test sequence number (running_number).
     * Returns null for numbers outside 1-6 (unknown scale).
     */
    static Integer getDivisor(int testNumber) {
        return switch (testNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }
}
