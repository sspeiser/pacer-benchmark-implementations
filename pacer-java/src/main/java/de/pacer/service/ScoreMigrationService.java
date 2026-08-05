package de.pacer.service;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.List;

@Service
public class ScoreMigrationService implements CommandLineRunner {
    private static final Logger log = LoggerFactory.getLogger(ScoreMigrationService.class);

    private final MigrationExecutor executor;

    public ScoreMigrationService(MigrationExecutor executor) {
        this.executor = executor;
    }

    @Override
    public void run(String... args) {
        if (executor.isAlreadyMigrated()) {
            return;
        }
        executor.performMigration();
    }

    @Service
    public static class MigrationExecutor {
        @PersistenceContext
        private EntityManager entityManager;
        private static final Logger log = LoggerFactory.getLogger(MigrationExecutor.class);

        @Transactional
        public void performMigration() {
            log.info("Starting test score points -> percentage migration...");

            List<Object[]> results = entityManager.createNativeQuery(
                    "SELECT tr.id, tr.points, t.running_number " +
                    "FROM test_results tr " +
                    "JOIN test_registrations tg ON tr.test_registration_id = tg.id " +
                    "JOIN tests t ON tg.test_id = t.id"
            ).getResultList();

            int migratedCount = 0;
            for (Object[] row : results) {
                Long id = ((Number) row[0]).longValue();
                Integer points = row[1] == null ? null : ((Number) row[1]).intValue();
                Integer runningNumber = ((Number) row[2]).intValue();

                if (points == null) continue;

                double divisor = getDivisor(runningNumber);
                if (divisor == -1) {
                    log.warn("No known scale for test number {} in result ID {}. Skipping.", runningNumber, id);
                    continue;
                }

                double percentageVal = (points / divisor) * 100;
                BigDecimal percentage = BigDecimal.valueOf(percentageVal).setScale(2, RoundingMode.HALF_UP);

                if (percentage.compareTo(BigDecimal.ZERO) < 0 || percentage.compareTo(new BigDecimal("100")) > 0) {
                    log.warn("Result ID {} converted to value outside 0-100: {}. Evidence of data quality problem.", id, percentage);
                }

                entityManager.createNativeQuery("UPDATE test_results SET score_percentage = :pct WHERE id = :id")
                        .setParameter("pct", percentage)
                        .setParameter("id", id)
                        .executeUpdate();
                migratedCount++;
            }

            log.info("Migrated {} test results.", migratedCount);
            markAsMigrated();
        }

        public boolean isAlreadyMigrated() {
            try {
                List<Object> history = entityManager.createNativeQuery("SELECT 1 FROM migration_history WHERE version = 'score-percentage'").getResultList();
                return !history.isEmpty();
            } catch (Exception e) {
                return false;
            }
        }

        private void markAsMigrated() {
            try {
                entityManager.createNativeQuery("CREATE TABLE IF NOT EXISTS migration_history (version TEXT PRIMARY KEY)").executeUpdate();
                entityManager.createNativeQuery("INSERT OR IGNORE INTO migration_history (version) VALUES ('score-percentage')").executeUpdate();
            } catch (Exception e) {
                log.error("Failed to mark migration as completed", e);
            }
        }

        private double getDivisor(int runningNumber) {
            return switch (runningNumber) {
                case 1, 2, 4, 5 -> 60.0;
                case 3, 6 -> 30.0;
                default -> -1.0;
            };
        }
    }
}
