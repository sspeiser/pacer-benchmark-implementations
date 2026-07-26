package de.pacer.config;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/**
 * One-time migration: converts legacy integer "points" column in test_results
 * to percentage (0–100) stored in the new "score" column.
 *
 * Divisor table (test running_number → divisor):
 *   Tests 1, 2, 4, 5 → 60
 *   Tests 3, 6        → 30
 *
 * Rows whose test number is outside 1–6 are left unconverted with a warning.
 * Null scores stay null. The migration is idempotent — rows where score IS NOT NULL
 * or points IS NULL are skipped.
 */
@Component
public class ScoreMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(ScoreMigration.class);

    @PersistenceContext
    private EntityManager em;

    @Override
    @Transactional
    public void run(ApplicationArguments args) throws Exception {
        /*
         * Convert rows where:
         * - points IS NOT NULL (legacy data still present)
         * - score IS NULL (not yet converted)
         * - test running_number is in (1..6) (known divisor)
         */
        int converted = em.createNativeQuery("""
                UPDATE test_results
                SET score = CASE
                    WHEN (SELECT t.running_number
                          FROM test_registrations tr
                          JOIN tests t ON tr.test_id = t.id
                          WHERE tr.id = test_results.test_registration_id) IN (1, 2, 4, 5)
                        THEN ((test_results.points / 60.0) * 100)
                    WHEN (SELECT t.running_number
                          FROM test_registrations tr
                          JOIN tests t ON tr.test_id = t.id
                          WHERE tr.id = test_results.test_registration_id) IN (3, 6)
                        THEN ((test_results.points / 30.0) * 100)
                END,
                    points = NULL
                WHERE test_results.points IS NOT NULL
                  AND test_results.score IS NULL
                  AND (SELECT t.running_number
                       FROM test_registrations tr
                       JOIN tests t ON tr.test_id = t.id
                       WHERE tr.id = test_results.test_registration_id) IN (1, 2, 3, 4, 5, 6)
                """).executeUpdate();

        log.info("Score migration: converted {} rows from points to percentage.", converted);

        // Warn about remaining unconverted rows (test number outside 1-6)
        var results = em.createNativeQuery("""
                SELECT tr.id, tr.points, t.running_number
                FROM test_results tr
                JOIN test_registrations tre ON tr.test_registration_id = tre.id
                JOIN tests t ON tre.test_id = t.id
                WHERE tr.points IS NOT NULL
                """).getResultList();

        for (Object row : results) {
            Object[] cols = (Object[]) row;
            Long id = ((Number) cols[0]).longValue();
            Number points = (Number) cols[1];
            int runningNumber = ((Number) cols[2]).intValue();
            log.warn("Score migration: skipping test_result id={} with {} points on test #{} "
                            + "(no known divisor — please review manually).",
                    id, points.intValue(), runningNumber);
        }

        // Warn about out-of-range converted values
        var outOfRange = em.createNativeQuery("""
                SELECT tr.id, tr.score, t.running_number
                FROM test_results tr
                JOIN test_registrations tre ON tr.test_registration_id = tre.id
                JOIN tests t ON tre.test_id = t.id
                WHERE tr.score IS NOT NULL AND (tr.score < 0 OR tr.score > 100)
                """).getResultList();

        for (Object row : outOfRange) {
            Object[] cols = (Object[]) row;
            Long id = ((Number) cols[0]).longValue();
            double score = ((Number) cols[1]).doubleValue();
            int runningNumber = ((Number) cols[2]).intValue();
            log.warn("Score migration: test_result id={} has score={} from test #{} "
                            + "(value outside 0-100 — possible data-quality issue).",
                    id, score, runningNumber);
        }
    }
}
