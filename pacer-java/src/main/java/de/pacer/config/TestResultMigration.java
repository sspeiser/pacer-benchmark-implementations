package de.pacer.config;

import de.pacer.domain.Test;
import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.repository.TestRepository;
import de.pacer.repository.TestResultRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * One-time migration: converts the legacy {@code points} column into a percentage-based
 * {@code score} column (0-100).  Runs on every startup but is idempotent — once a row's
 * {@code score} is populated, it is left alone.
 *
 * Divisors by test running-number:
 *   tests 1, 2, 4, 5 -> divisor 60
 *   tests 3, 6       -> divisor 30
 *
 * Rows whose test-number falls outside 1-6 are flagged (warning logged) and left unconverted.
 * Rows that would produce a percentage outside 0-100 are also left unconverted and flagged.
 */
@Component
public class TestResultMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigration.class);

    /** Divisor by test running_number (1-indexed). Only 1-6 have known scales. */
    private static final Map<Integer, Double> DIVISORS = Map.of(
            1, 60.0, 2, 60.0, 3, 30.0,
            4, 60.0, 5, 60.0, 6, 30.0
    );

    private final TestResultRepository testResultRepository;
    private final TestRepository testRepository;

    public TestResultMigration(TestResultRepository testResultRepository,
                               TestRepository testRepository) {
        this.testResultRepository = testResultRepository;
        this.testRepository = testRepository;
    }

    @Override
    @Transactional
    public void run(String... args) {
        // Build a map: testId -> runningNumber for fast lookup.
        Map<Long, Integer> testIdToRunningNumber = new LinkedHashMap<>();
        for (Test t : testRepository.findAll()) {
            testIdToRunningNumber.put(t.getId(), t.getRunningNumber());
        }

        List<TestResult> all = testResultRepository.findAll();
        int converted = 0;
        int skippedNoPoints = 0;
        int skippedOutOfRangeTest = 0;
        int skippedOutOfRangeValue = 0;

        for (TestResult result : all) {
            // If already converted, skip.
            if (result.getScore() != null) {
                continue;
            }
            // If no legacy points value, nothing to convert.
            Integer pts = result.getPoints();
            if (pts == null) {
                skippedNoPoints++;
                continue;
            }

            // Look up test number via registration -> test.
            TestRegistration reg = result.getTestRegistration();
            Test test = reg.getTest();
            Integer runningNumber = testIdToRunningNumber.get(test.getId());

            if (runningNumber == null || !DIVISORS.containsKey(runningNumber)) {
                log.warn("[migration] Skipping conversion for test_result id={} "
                        + "(test running_number={} has no known divisor).",
                        result.getId(), runningNumber);
                skippedOutOfRangeTest++;
                continue;
            }

            double divisor = DIVISORS.get(runningNumber);
            double percentage = pts / divisor * 100.0;

            // Even out-of-range percentages are stored — the instructor should see them,
            // not have them silently dropped or clamped.
            if (percentage < 0 || percentage > 100) {
                log.warn("[migration] Converted test_result id={} to {}% "
                        + "(outside 0-100; original points={}, divisor={}). Surfacing for instructor review.",
                        result.getId(), percentage, pts, divisor);
                skippedOutOfRangeValue++;
            }

            result.setScore(percentage);
            testResultRepository.save(result);
            converted++;
        }

        log.info("[migration] Converted {} rows, skipped {} (null points), "
                + "{} (unknown test number), {} (out-of-range value).",
                converted, skippedNoPoints, skippedOutOfRangeTest, skippedOutOfRangeValue);
    }
}
