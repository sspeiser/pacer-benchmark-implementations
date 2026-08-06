package de.pacer.service;

import jakarta.persistence.EntityManager;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * One-time migration: convert existing test-result "points" to percentages.
 * <p>
 * Divisor mapping based on a course's test running number (the order a test is defined within that course):
 * <pre>
 * Test 1, 2, 4, 5 → divisor 60
 * Test 3, 6        → divisor 30
 * </pre>
 * Any other test number is treated as unknown and the row is NOT converted.
 */
@Service
@Order(-1) // Run early, before normal query logic depends on percentages
public class MigrationService implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(MigrationService.class);

    /** The divisor per running number — only 1 through 6 are known scales. Index 0 unused for convenience. */
    private static final int[] DIVISORS = new int[]{0, 60, 60, 30, 60, 60, 30};

    private final EntityManager em;
    private final PlatformTransactionManager txManager;

    public MigrationService(EntityManager em, PlatformTransactionManager txManager) {
        this.em = em;
        this.txManager = txManager;
    }

    @Override
    public void run(String... args) {
        // Wrap in a transaction programmatically since CommandLineRunner.run is outside default transactions.
        TransactionTemplate tx = new TransactionTemplate(txManager);
        tx.execute(status -> {
            tryMigrateInternal();
            return null;
        });
    }

    /** Internal migration logic running inside a transaction. */
    private void tryMigrateInternal() {
        // If any rows already have a percentageScore, assume migration ran previously.
        Long migratedCount = em.createQuery(
                        "SELECT COUNT(t) FROM TestResult t WHERE t.percentageScore IS NOT NULL", Long.class)
                .getSingleResult();

        if (migratedCount > 0) {
            log.info("Migration already ran ({} rows have percentage_score). Skipping.", migratedCount);
            return;
        }

        // Get test results that still have a points value but no percentageScore yet.
        java.util.List<Object[]> rawRows = em.createQuery(
                        "SELECT t.id, t.points, te.runningNumber FROM TestResult t " +
                        "JOIN t.testRegistration tr " +
                        "JOIN tr.test te WHERE t.points IS NOT NULL")
                .getResultList();

        if (rawRows.isEmpty()) {
            log.info("No existing points to migrate.");
            return;
        }

        int converted = 0;
        for (Object[] row : rawRows) {
            Long id = (Long) row[0];
            Integer points = (Integer) row[1];
            Integer rn = (Integer) row[2];

            if (rn == null || rn < 1 || rn > 6) {
                log.warn("Test result id={} has running_number={}; no known divisor, " +
                        "leaving unconverted for manual review.", id, rn);
                continue;
            }

            double percentage = points / (double) DIVISORS[rn] * 100.0;
            log.info("Converting result {}: {} / {} * 100 = {}", id, points, DIVISORS[rn], percentage);

            em.createNativeQuery("UPDATE test_results SET percentage_score = ? WHERE id = ?")
                    .setParameter(1, percentage)
                    .setParameter(2, id)
                    .executeUpdate();
            converted++;
        }

        if (converted > 0) {
            log.info("Migration complete: {} rows converted from points to percentage.", converted);
        }
    }
}
