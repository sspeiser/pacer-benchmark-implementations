package de.pacer.config;

import de.pacer.domain.Test;
import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.repository.TestRepository;
import de.pacer.repository.TestResultRepository;
import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Handles one-time migration of test results from points to percentage scores.
 *
 * Migration rules:
 * - Test number (runningNumber) determines the divisor for conversion
 * - Tests 1, 2, 4, 5 use divisor 60 -> percentage = points / 60 * 100
 * - Test 3, 6 use divisor 30 -> percentage = points / 30 * 100
 */
@Component
public class DataMigration {

    private static final Logger log = LoggerFactory.getLogger(DataMigration.class);

    // Divisor for each test running number (based on spec)
    private static final Map<Integer, Integer> DIVISORS = new HashMap<>();
    static {
        DIVISORS.put(1, 60);
        DIVISORS.put(2, 60);
        DIVISORS.put(3, 30);
        DIVISORS.put(4, 60);
        DIVISORS.put(5, 60);
        DIVISORS.put(6, 30);
    }

    private final TestResultRepository testResultRepository;
    private final TestRepository testRepository;

    @PersistenceContext
    private EntityManager entityManager;

    public DataMigration(TestResultRepository testResultRepository, TestRepository testRepository) {
        this.testResultRepository = testResultRepository;
        this.testRepository = testRepository;
    }

    @EventListener(ApplicationReadyEvent.class)
    @Transactional
    public void migrate() {
        log.info("Starting test result migration from points to percentage...");

        // Check if we have any records with null score (migration needed)
        Number countObj = (Number) entityManager.createNativeQuery(
                "SELECT COUNT(*) FROM test_results WHERE score IS NULL AND points IS NOT NULL")
                .getSingleResult();
        
        long countWithNullScore = countObj.longValue();

        log.info("Found {} records needing migration", countWithNullScore);

        if (countWithNullScore == 0) {
            log.info("Migration already applied or no data to migrate");
            return;
        }

        // Get all result IDs that need migration - single column returns values directly, not arrays
        List<Long> resultIds = new ArrayList<>();
        
        @SuppressWarnings("unchecked")
        List<Object> idRows = entityManager.createNativeQuery(
                "SELECT id FROM test_results WHERE score IS NULL AND points IS NOT NULL")
                .getResultList();

        for (Object row : idRows) {
            resultIds.add(((Number) row).longValue());
        }

        log.info("Processing {} records", resultIds.size());

        int migratedCount = 0;
        int skippedCount = 0;
        StringBuilder warnings = new StringBuilder();

        for (Long resultId : resultIds) {
            // Get the TestResult entity to access the registration chain
            TestResult result = entityManager.find(TestResult.class, resultId);
            
            if (result == null || result.getTestRegistration() == null) {
                warnings.append("TestResult id=").append(resultId)
                        .append(": missing test registration\n");
                skippedCount++;
                continue;
            }

            TestRegistration reg = result.getTestRegistration();
            if (reg.getTest() == null) {
                warnings.append("TestResult id=").append(resultId)
                        .append(": missing test\n");
                skippedCount++;
                continue;
            }

            Test test = reg.getTest();
            int runningNumber = test.getRunningNumber();

            // Check if we have a divisor for this test number
            Integer divisor = DIVISORS.get(runningNumber);
            if (divisor == null) {
                warnings.append("TestResult id=").append(resultId)
                        .append(": test ").append(test.getId())
                        .append(" has running_number ").append(runningNumber)
                        .append(" outside 1-6, cannot determine divisor\n");
                skippedCount++;
                continue;
            }

            // Read the old points value using native query - cast to Integer explicitly
            Object pointsObj = entityManager.createNativeQuery(
                    "SELECT points FROM test_results WHERE id = :id")
                    .setParameter("id", resultId)
                    .getSingleResult();
            
            Integer points = null;
            if (pointsObj instanceof Number) {
                points = ((Number) pointsObj).intValue();
            }

            // Only skip if points is truly null - 0 is a valid value!
            if (points == null) {
                skippedCount++;
                continue;
            }

            // Convert to percentage
            double percentage = (double) points / divisor * 100.0;

            // Validate range - but don't clamp, just record warning if outside
            if (percentage < 0 || percentage > 100) {
                warnings.append("TestResult id=").append(resultId)
                        .append(": converted value ").append(String.format("%.2f", percentage))
                        .append("% is outside valid range 0-100, storing as-is\n");
            }

            // Update the score directly via native query
            entityManager.createNativeQuery(
                    "UPDATE test_results SET score = :score WHERE id = :id")
                    .setParameter("score", percentage)
                    .setParameter("id", resultId)
                    .executeUpdate();

            migratedCount++;
        }

        log.info("Migration complete: {} records migrated, {} skipped", migratedCount, skippedCount);

        if (warnings.length() > 0) {
            log.warn("Migration warnings:\n{}", warnings.toString());
        }

        // Drop the old 'points' column after successful migration
        try {
            entityManager.createNativeQuery(
                    "ALTER TABLE test_results DROP COLUMN points")
                    .executeUpdate();
            log.info("Dropped old 'points' column from test_results table");
        } catch (Exception e) {
            log.warn("Could not drop points column: {}", e.getMessage());
        }
    }
}
