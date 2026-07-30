package de.pacer.service;

import de.pacer.domain.*;
import de.pacer.repository.*;
import org.springframework.boot.CommandLineRunner;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.util.*;

@Service
public class TestResultMigrationService implements CommandLineRunner {
    private static final Logger log = LoggerFactory.getLogger(TestResultMigrationService.class);

    private final TestResultRepository testResultRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestRepository testRepository;

    public TestResultMigrationService(TestResultRepository testResultRepository,
                                      TestRegistrationRepository testRegistrationRepository,
                                      TestRepository testRepository) {
        this.testResultRepository = testResultRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.testRepository = testRepository;
    }

    @Override
    @Transactional
    public void run(String... args) {
        migrate();
    }

    @Transactional
    public void migrate() {
        log.info("Checking for TestResult migration (points -> score)...");

        // We use a native query to find results that still have values in the old 'points' column
        // but might not have them in the new 'score' column.
        // Note: In H2/SQLite, if we renamed the field and Hibernate added a new column,
        // the old column 'points' should still be there.
        List<Object[]> resultsWithPoints = testResultRepository.getNativeResultsWithPoints();

        if (resultsWithPoints.isEmpty()) {
            log.info("No pending TestResult migrations found.");
            return;
        }

        log.info("Migrating {} test results...", resultsWithPoints.size());
        int convertedCount = 0;
        int warningCount = 0;

        for (Object[] row : resultsWithPoints) {
            Long id = ((Number) row[0]).longValue();
            Double oldPoints = (row[1] != null) ? ((Number) row[1]).doubleValue() : null;

            if (oldPoints == null) continue;

            TestResult result = testResultRepository.findById(id).orElse(null);
            if (result == null) continue;

            // If score is already set, we assume it's migrated or manually entered.
            // But the spec says "safe against a database that already holds test results in the old shape".
            // To be idempotent and safe: if result.getScore() is null, migrate.
            if (result.getScore() != null) {
                continue;
            }

            TestRegistration reg = result.getTestRegistration();
            if (reg == null) {
                log.warn("Result ID {} has no registration, skipping migration", id);
                warningCount++;
                continue;
            }

            Test test = reg.getTest();
            int runningNumber = test.getRunningNumber();
            Double divisor = getDivisorForTest(runningNumber);

            if (divisor == null) {
                log.warn("Result ID {} for test #{} has no known scale, leaving unconverted", id, runningNumber);
                // We leave it as is (score remains null).
                warningCount++;
                continue;
            }

            double percentage = (oldPoints / divisor) * 100.0;
            if (percentage < 0 || percentage > 100) {
                log.warn("Result ID {} converts to out-of-range value: {}%", id, percentage);
                // Store anyway as per spec: "Do not clamp it."
            }

            result.setScore(BigDecimal.valueOf(percentage));
            testResultRepository.save(result);
            convertedCount++;
        }

        log.info("Migration complete. Converted: {}, Warnings: {}", convertedCount, warningCount);
    }

    private Double getDivisorForTest(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60.0;
            case 3, 6 -> 30.0;
            default -> null;
        };
    }
}
