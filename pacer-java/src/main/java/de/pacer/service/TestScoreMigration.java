package de.pacer.service;

import jakarta.persistence.EntityManager;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * One-time migration that converts historical raw point scores to standardized percentages (0–100).
 * <p>
 * Divisors by test running number:
 *   Tests 1, 2, 4, 5 → divide raw points by 60 (then multiply by 100)
 *   Tests 3, 6       → divide raw points by 30 (then multiply by 100)
 * </p>
 * <p>
 * This migration is idempotent: it tracks state in an auxiliary {@code application_settings}
 * table so that repeated runs are no-ops.  Out-of-bounds or unmapped results are logged as
 * warnings but NOT clamped, preserving data integrity during the transition period.
 */
@Service
public class TestScoreMigration {

    private static final Logger log = LoggerFactory.getLogger(TestScoreMigration.class);

    private static final String MIGRATION_KEY = "test_score_migration_completed";

    private final EntityManager em;

    public TestScoreMigration(EntityManager em) {
        this.em = em;
    }

    /**
     * Determine divisor for a given test running number.
     * Returns null for unmapped test numbers.
     */
    private static Integer getDivisor(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6       -> 30;
            default         -> null;
        };
    }

    /**
     * Called once after the application is fully initialized.
     * If migration was not yet applied, converts all historical scores and records completion flag.
     */
    @EventListener(ApplicationReadyEvent.class)
    @Transactional
    public void migrateHistoricalScores() {
        if (isMigrationComplete()) {
            log.info("Test-score migration already completed — skipping.");
            return;
        }

        log.info("Starting test-score migration: converting raw points → percentages...");

        // Query all results that have non-null points, joined to get the test's running number.
        // Native SQL avoids JPA lazy-loading edge cases during batch migration.
        String selectSql = """
                SELECT tr.id AS id, tr.points AS points, t.running_number AS rn
                FROM test_results tr
                JOIN test_registrations tre ON tre.id = tr.test_registration_id
                JOIN tests t ON t.id = tre.test_id
                WHERE tr.points IS NOT NULL
                """;

        var results = em.createNativeQuery(selectSql);
        // Results come back as Object[] per row: [id (Long), points (Integer), rn (Integer)]
        java.util.List<Object[]> rows = results.getResultList();

        int converted = 0;
        int warned = 0;

        for (Object[] row : rows) {
            Number idNum = toNumber(row[0]);
            Integer rawPoints = toInteger(row[1]);
            Integer runningNumber = toInteger(row[2]);

            if (idNum == null || rawPoints == null || runningNumber == null) {
                log.warn("[migration] Skipping TestResult with unexpected null columns");
                warned++;
                continue;
            }

            Long id = idNum.longValue();

            Integer divisor = getDivisor(runningNumber);
            if (divisor == null) {
                log.warn("[migration] TestResult id={} belongs to unmapped test#{} — keeping raw value {} and skipping.",
                        id, runningNumber, rawPoints);
                warned++;
                continue;
            }

            // Convert: percentage = (raw / divisor) * 100
            double percentage = ((double) rawPoints / divisor) * 100.0;
            int roundedPercent = (int) Math.round(percentage);

            if (roundedPercent < 0 || roundedPercent > 100) {
                log.warn("[migration] Converted value for TestResult id={} (raw={}, test#{}) is {} — outside 0-100 range.",
                        id, rawPoints, runningNumber, roundedPercent);
                warned++;
                // DO NOT clamp — we still store the true converted value per specs
            }

            em.createNativeQuery(
                    "UPDATE test_results SET points = ?2 WHERE id = ?1")
                    .setParameter(1, id)
                    .setParameter(2, roundedPercent)
                    .executeUpdate();
            converted++;
        }

        // Mark migration as complete for idempotency
        markMigrationComplete();

        log.info("Test-score migration finished. Converted: {} results. Warnings: {}", converted, warned);
    }

    private Integer toInteger(Object o) {
        if (o == null) return null;
        return ((Number) o).intValue();
    }

    private Long toLong(Object o) {
        if (o == null) return null;
        return ((Number) o).longValue();
    }

    private Number toNumber(Object o) {
        if (o == null) return null;
        if (o instanceof Number n) return n;
        throw new IllegalStateException("Unexpected column type: " + o.getClass());
    }

    // ------------------------------------------------------------------
    // Idempotency helpers backed by application_settings table
    // ------------------------------------------------------------------

    private boolean isMigrationComplete() {
        // Ensure tracking table exists before querying it
        em.createNativeQuery("CREATE TABLE IF NOT EXISTS application_settings (key TEXT PRIMARY KEY, value TEXT)")
                .executeUpdate();

        String sql = """
                SELECT COUNT(*) AS cnt FROM application_settings
                WHERE key = ?1 AND value = 'true'
                """;
        Number count = (Number) em.createNativeQuery(sql)
                .setParameter(1, MIGRATION_KEY)
                .getSingleResult();
        return count != null && count.longValue() > 0;
    }

    private void markMigrationComplete() {
        // Ensure the tracking table exists (DDL handled inline to avoid schema dependency issues)
        em.createNativeQuery("CREATE TABLE IF NOT EXISTS application_settings (key TEXT PRIMARY KEY, value TEXT)")
                .executeUpdate();

        em.createNativeQuery(
                "INSERT OR REPLACE INTO application_settings (key, value) VALUES (?, ?)")
                .setParameter(1, MIGRATION_KEY)
                .setParameter(2, "true")
                .executeUpdate();
    }
}
