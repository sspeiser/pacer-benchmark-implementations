package de.pacer.service;

import de.pacer.domain.Test;
import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.repository.TestResultRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Map;

/**
 * One-time migration that converts the legacy 'points' column to 'percentage'.
 * 
 * Historical scales by test position (running_number):
 * - Tests 1, 2, 4, 5: out of 60 points
 * - Tests 3, 6: out of 30 points
 * 
 * Conversion formula: percentage = (points / divisor) * 100
 * 
 * Idempotent: safe to run multiple times. Only converts rows where percentage IS NULL
 * and points IS NOT NULL.
 * 
 * Rows with test numbers outside 1-6 are left unmigrated and logged as warnings.
 * Rows that convert to a value outside 0-100 are stored as-is (not clamped) and warned about.
 */
@Component
public class PointsToPercentageMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(PointsToPercentageMigration.class);

    /**
     * Divisor for each test position (running_number).
     * Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30.
     */
    private static final Map<Integer, Double> DIVISORS = Map.of(
            1, 60.0,
            2, 60.0,
            3, 30.0,
            4, 60.0,
            5, 60.0,
            6, 30.0
    );

    private final TestResultRepository testResultRepository;

    public PointsToPercentageMigration(TestResultRepository testResultRepository) {
        this.testResultRepository = testResultRepository;
    }

    @Override
    @Transactional
    public void run(String... args) {
        long unmigratedCount = testResultRepository.countUnmigratedWithPoints();
        if (unmigratedCount == 0) {
            log.info("No un-migrated test results found. Migration already complete or no data to migrate.");
            return;
        }

        log.info("Starting points → percentage migration. {} row(s) need conversion.", unmigratedCount);

        List<TestResult> unmigratedResults = testResultRepository.findUnmigratedWithPoints();
        int converted = 0;
        int warnedUnknownScale = 0;
        int warnedOutOfRange = 0;

        for (TestResult result : unmigratedResults) {
            Integer points = result.getPoints();
            if (points == null) {
                continue;
            }

            TestRegistration registration = result.getTestRegistration();
            Test test = registration.getTest();
            int runningNumber = test.getRunningNumber();

            Double divisor = DIVISORS.get(runningNumber);
            if (divisor == null) {
                // Unknown test position - cannot determine scale
                String msg = String.format(
                        "WARN: Test result id=%d has points=%d but test running_number=%d is not in known scale range (1-6). Row left unmigrated.",
                        result.getId(), points, runningNumber);
                log.warn(msg);
                warnedUnknownScale++;
                continue;
            }

            double percentage = (points / divisor) * 100.0;

            if (percentage < 0 || percentage > 100) {
                // Value out of expected range - store it but warn
                String msg = String.format(
                        "WARN: Test result id=%d converted points=%d to %.2f%% which is outside 0-100. Stored as-is (not clamped).",
                        result.getId(), points, percentage);
                log.warn(msg);
                warnedOutOfRange++;
            }

            result.setPercentage(percentage);
            testResultRepository.save(result);
            converted++;
        }

        log.info("Migration complete: {} row(s) converted, {} unknown-scale warnings, {} out-of-range warnings.",
                converted, warnedUnknownScale, warnedOutOfRange);
    }
}
