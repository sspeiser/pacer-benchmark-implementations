package de.pacer.config;

import de.pacer.domain.Test;
import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.repository.TestRegistrationRepository;
import de.pacer.repository.TestResultRepository;
import jakarta.persistence.EntityManager;
import jakarta.persistence.TypedQuery;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Idempotent startup migration that converts legacy raw "points" stored in
 * {@link TestResult} into percentages (0–100). The same column is repurposed
 * to hold percentage values after conversion.
 * <p>
 * <b>Divisor mapping (based on test runningNumber)</b>
 * <ul>
 *   <li>Tests 1, 2, 4, 5 → divisor 60</li>
 *   <li>Tests 3, 6        → divisor 30</li>
 * </ul>
 * Tests with unknown numbers are left unconverted and a WARNING is logged.
 * <p>
 * <b>Edge cases</b>
 * <ul>
 *   <li><code>null</code> scores remain <code>null</code>.</li>
 *   <li>Calculated percentages outside 0–100 are stored as-is (no clamping)
 *       so manual intervention can review them. An INFO log is emitted.</li>
 * </ul>
 */
@Component
public class TestResultPointsToPercentMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultPointsToPercentMigration.class);

    // Divisor lookup keyed by test runningNumber.
    private static final Map<Integer, Integer> DIVISORS = new HashMap<>();

    static {
        DIVISORS.put(1, 60);   DIVISORS.put(2, 60);
        DIVISORS.put(4, 60);   DIVISORS.put(5, 60);
        DIVISORS.put(3, 30);   DIVISORS.put(6, 30);
    }

    private static final String MIGRATION_KEY = "points_to_percent";

    private final EntityManager em;
    private final TestResultRepository testResultRepository;
    private final TestRegistrationRepository testRegistrationRepository;

    public TestResultPointsToPercentMigration(EntityManager em,
                                              TestResultRepository testResultRepository,
                                              TestRegistrationRepository testRegistrationRepository) {
        this.em = em;
        this.testResultRepository = testResultRepository;
        this.testRegistrationRepository = testRegistrationRepository;
    }

    @Override
    public void run(String... args) {
        if (isAlreadyApplied()) {
            log.info("Migration '{}' already applied. Skipping.", MIGRATION_KEY);
            return;
        }

        log.info("Running migration '{}': converting raw score points to percentages.", MIGRATION_KEY);
        convertPointsToPercentages();
        markApplied();
        log.info("Migration '{}' completed successfully.", MIGRATION_KEY);
    }

    // -----------------------------------------------------------------------
    // Core conversion logic
    // -----------------------------------------------------------------------

    @Transactional
    public void convertPointsToPercentages() {
        // Fetch all test registrations eagerly with user and test joined.
        String jpql = "SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.test";
        List<TestRegistration> registrations = em.createQuery(jpql, TestRegistration.class).getResultList();
        if (registrations.isEmpty()) {
            log.info("No test registrations found – migration is a no-op.");
            return;
        }

        int convertedCount = 0;
        int nullSkipped = 0;
        int unknownTestSkipped = 0;
        int outOfRangeWarning = 0;

        for (TestRegistration reg : registrations) {
            // Find the result via JPQL (emits JOIN, safe with Hibernate).
            String resultJpql = "SELECT tr FROM TestResult tr WHERE tr.testRegistration.id = :rid";
            TypedQuery<TestResult> query = em.createQuery(resultJpql, TestResult.class);
            query.setParameter("rid", reg.getId());
            List<TestResult> results = query.getResultList();

            for (TestResult result : results) {
                Integer rawPoints = result.getPoints();

                // Null scores: leave untouched.
                if (rawPoints == null) {
                    nullSkipped++;
                    continue;
                }

                Test test = reg.getTest();
                int runningNumber = test.getRunningNumber();
                Integer divisor = DIVISORS.get(runningNumber);

                // Unknown test number: leave unconverted, warn.
                if (divisor == null) {
                    log.warn("Migration '{}': unknown test runningNumber {} (id={}). "
                            + "Raw score {} left unchanged on result id={} for user {}. "
                            + "Manual conversion recommended.",
                            MIGRATION_KEY, runningNumber, test.getId(),
                            rawPoints, result.getId(), reg.getUser().getEmail());
                    unknownTestSkipped++;
                    continue;
                }

                double percentage = rawPoints * 100.0 / divisor;
                int roundedPercentage = (int) Math.round(percentage);
                result.setPoints(roundedPercentage);

                if (roundedPercentage < 0 || roundedPercentage > 100) {
                    log.info("Migration '{}': result id={} for user {} has out-of-range "
                            + "percentage {}% (raw={}, divisor={}). Stored as-is for review.",
                            MIGRATION_KEY, result.getId(), reg.getUser().getEmail(),
                            roundedPercentage, rawPoints, divisor);
                    outOfRangeWarning++;
                }

                convertedCount++;
            }
        }

        log.info("Migration '{}': converted {} results, skipped {} null scores, "
                + "{} unknown-test results, flagged {} out-of-range values.",
                MIGRATION_KEY, convertedCount, nullSkipped, unknownTestSkipped, outOfRangeWarning);
    }

    // -----------------------------------------------------------------------
    // Idempotency tracking via schema_migrations table
    // -----------------------------------------------------------------------

    private boolean isAlreadyApplied() {
        String sql = """
                SELECT COUNT(*) FROM schema_migrations \
                WHERE migration = ?""";
        Number count = (Number) em.createNativeQuery(sql).setParameter(1, MIGRATION_KEY).getSingleResult();
        return (int) count > 0;
    }

    private void markApplied() {
        String sql = """
                INSERT INTO schema_migrations (migration) \
                SELECT ? WHERE NOT EXISTS (\
                    SELECT 1 FROM schema_migrations WHERE migration = ?\
                )""";
        em.createNativeQuery(sql).setParameter(1, MIGRATION_KEY).setParameter(2, MIGRATION_KEY).executeUpdate();
    }
}
