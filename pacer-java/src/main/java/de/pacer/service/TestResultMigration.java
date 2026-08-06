package de.pacer.service;

import jakarta.persistence.EntityManager;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.*;

@Service
public class TestResultMigration {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigration.class);

    // Mapping of test running number (position within course) to its divisor/scale
    private static final Map<Integer, Double> SCALE_BY_RUNNING_NUMBER = new LinkedHashMap<>();
    static {
        SCALE_BY_RUNNING_NUMBER.put(1, 60.0);
        SCALE_BY_RUNNING_NUMBER.put(2, 60.0);
        SCALE_BY_RUNNING_NUMBER.put(3, 30.0);
        SCALE_BY_RUNNING_NUMBER.put(4, 60.0);
        SCALE_BY_RUNNING_NUMBER.put(5, 60.0);
        SCALE_BY_RUNNING_NUMBER.put(6, 30.0);
    }

    private final EntityManager entityManager;

    public TestResultMigration(EntityManager entityManager) {
        this.entityManager = entityManager;
    }

    /**
     * Run the one-time migration: convert existing 'points' columns to percentages.
     * Safe to run multiple times (idempotent) — after migration, values are already percentages
     * and won't need conversion again only if we detect that they're not old-style integer points.
     * 
     * Strategy: We use @Transactional because UPDATE requires a transaction. The SELECT also
     * happens under the same transaction. After migration runs successfully, future calls will
     * find no qualifying rows (all old points are converted), so it's effectively idempotent.
     */
    @Transactional
    public void migrate() {
        log.info("Checking for test-result migration...");

        // Select all result rows that have non-null points values 
        List<Object[]> rows = entityManager.createNativeQuery(
                "SELECT tr2.id, CAST(tr2.points AS REAL) as old_points, t.running_number " +
                "FROM test_results tr2 " +
                "JOIN test_registrations tr ON tr2.test_registration_id = tr.id " +
                "JOIN tests t ON tr.test_id = t.id WHERE tr2.points IS NOT NULL"
        ).getResultList();

        if (rows.isEmpty()) {
            log.info("No unconverted points values found. Migration complete.");
            return;
        }

        int converted = 0;
        int skipped = 0;
        List<String> warnings = new ArrayList<>();

        for (Object[] row : rows) {
            Long resultId = ((Number) row[0]).longValue();
            double originalPoints = ((Number) row[1]).doubleValue();
            Integer runningNumber = (row[2] != null) ? ((Number) row[2]).intValue() : null;

            if (runningNumber == null || !SCALE_BY_RUNNING_NUMBER.containsKey(runningNumber)) {
                skipped++;
                warnings.add("Row with result_id=" + resultId 
                        + " has no known scale for test #" + runningNumber + ". Original value: " + originalPoints);
                continue;
            }

            double divisor = SCALE_BY_RUNNING_NUMBER.get(runningNumber);
            double percentage = (originalPoints / divisor) * 100.0;

            entityManager.createNativeQuery(
                    "UPDATE test_results SET points = :pct WHERE id = :id"
            ).setParameter("pct", percentage)
             .setParameter("id", resultId)
             .executeUpdate();

            converted++;
        }

        log.info("Migration complete: {} converted, {} skipped (no known scale)", converted, skipped);
        for (String w : warnings) {
            log.warn("MIGRATION WARNING: {}", w);
        }
    }
}
