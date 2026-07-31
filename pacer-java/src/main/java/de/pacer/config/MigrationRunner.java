package de.pacer.config;

import de.pacer.domain.TestResult;
import de.pacer.repository.TestRegistrationRepository;
import de.pacer.repository.TestResultRepository;
import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Runs the points-to-percentage migration on application startup.
 * Uses @Transactional to ensure all entity operations happen in one persistence context.
 */
@Component
@Order(Integer.MAX_VALUE - 1000)
public class MigrationRunner implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(MigrationRunner.class);

    private static final Map<Integer, Integer> DIVISORS = new HashMap<>();
    static {
        DIVISORS.put(1, 60);
        DIVISORS.put(2, 60);
        DIVISORS.put(3, 30);
        DIVISORS.put(4, 60);
        DIVISORS.put(5, 60);
        DIVISORS.put(6, 30);
    }

    @PersistenceContext
    private EntityManager entityManager;

    private final TestResultRepository testResultRepository;
    private final TestRegistrationRepository testRegistrationRepository;

    public MigrationRunner(TestResultRepository testResultRepository,
                           TestRegistrationRepository testRegistrationRepository) {
        this.testResultRepository = testResultRepository;
        this.testRegistrationRepository = testRegistrationRepository;
    }

    @Override
    public void run(String... args) {
        migrate();
    }

    @Transactional
    public void migrate() {
        try {
            log.info("Running startup migrations...");

            // Ensure score column exists in database
            try {
                entityManager.createNativeQuery(
                        "ALTER TABLE test_results ADD COLUMN score DOUBLE")
                        .executeUpdate();
                log.info("[ScoreMigration] Added 'score' column.");
            } catch (Exception e) {
                // Column already exists
            }

            // Check if legacy points column exists
            boolean hasPoints = false;
            try {
                hasPoints = !entityManager.createNativeQuery(
                        "SELECT name FROM pragma_table_info('test_results') WHERE name='points'")
                        .getResultList().isEmpty();
            } catch (Exception e) {
                log.warn("[ScoreMigration] Could not check points column: {}", e.getMessage());
            }

            if (!hasPoints) {
                log.info("[ScoreMigration] No legacy 'points' column found.");
                log.info("Startup migrations complete.");
                return;
            }

            // Read all result IDs and registration IDs via native query
            List<Object[]> rows = entityManager.createNativeQuery(
                    "SELECT tr.id, tr.test_registration_id FROM test_results tr")
                    .getResultList();

            int converted = 0, skipped = 0;

            for (Object[] row : rows) {
                Long resultId = toLong(row[0]);
                Long regId = toLong(row[1]);

                // Load the managed entity within this transaction
                TestResult tr = entityManager.find(TestResult.class, resultId);
                if (tr == null) continue;
                if (tr.getScore() != null) continue; // Already migrated

                // Read legacy points value
                Integer points = null;
                try {
                    Object val = entityManager.createNativeQuery(
                            "SELECT points FROM test_results WHERE id = " + resultId)
                            .getSingleResult();
                    if (val instanceof Number) points = ((Number) val).intValue();
                } catch (Exception ignored) {
                    continue;
                }
                if (points == null) continue;

                // Look up test running number
                var regOpt = testRegistrationRepository.findById(regId);
                if (regOpt.isEmpty()) {
                    warn(resultId, "references missing registration");
                    skipped++;
                    continue;
                }

                int runningNumber = regOpt.get().getTest().getRunningNumber();
                Integer divisor = DIVISORS.get(runningNumber);

                if (divisor == null) {
                    warn(resultId, "Test #" + runningNumber + " has no known divisor");
                    skipped++;
                    continue;
                }

                double percentage = (double) points / divisor * 100.0;

                if (percentage < 0 || percentage > 100) {
                    System.err.println("[ScoreMigration] WARNING: TestResult id=" + resultId +
                            " → points=" + points + " / divisor=" + divisor +
                            " = " + String.format("%.2f", percentage) + "% (outside 0-100); stored as-is.");
                }

                // tr is a managed entity in this persistence context
                tr.setScore(percentage);
                converted++;
            }

            // Flush and clear to ensure data is written and persistence context cleaned
            entityManager.flush();
            entityManager.clear();

            log.info("[ScoreMigration] Converted {}, skipped {}", converted, skipped);
            log.info("Startup migrations complete.");
        } catch (Exception e) {
            log.error("Startup migration FAILED", e);
            // Mark for rollback but don't rethrow - we want the app to start
            try {
                entityManager.getTransaction().setRollbackOnly();
            } catch (Exception ignored) {}
        }
    }

    private void warn(Long resultId, String reason) {
        System.err.println("[ScoreMigration] WARNING: TestResult id=" + resultId + " → " + reason);
    }

    private static Long toLong(Object o) {
        if (o instanceof Number n) return n.longValue();
        return Long.parseLong(o.toString());
    }
}
