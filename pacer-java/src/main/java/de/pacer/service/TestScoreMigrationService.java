package de.pacer.service;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.repository.TestResultRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Map;

/**
 * One-time migration: converts legacy integer points values to percentages (0-100).
 * Safe to run multiple times (idempotent) — skips results already migrated.
 */
@Service
public class TestScoreMigrationService {

    private static final Logger log = LoggerFactory.getLogger(TestScoreMigrationService.class);

    private static final Map<Integer, Integer> DIVISORS = Map.of(
            1, 60, 2, 60, 3, 30, 4, 60, 5, 60, 6, 30
    );

    private final TestResultRepository testResultRepository;

    public TestScoreMigrationService(TestResultRepository testResultRepository) {
        this.testResultRepository = testResultRepository;
    }

    @EventListener(ApplicationReadyEvent.class)
    @Transactional
    public void migrate() {
        List<TestResult> allResults = testResultRepository.findAll();
        int converted = 0;
        int skipped = 0;

        for (TestResult result : allResults) {
            Integer legacyPoints = result.getPoints();
            if (legacyPoints == null) continue;
            // Already migrated: percentage is set and points was cleared, skip
            if (result.getPercentage() != null) {
                // Points still present but percentage already set — this means a previous
                // run partially completed. Clear the stale points column.
                result.setPoints(null);
                skipped++;
                continue;
            }

            TestRegistration reg = result.getTestRegistration();
            int runningNumber = reg.getTest().getRunningNumber();
            Integer divisor = DIVISORS.get(runningNumber);

            if (divisor == null) {
                log.warn("Cannot migrate test result id={} (registration id={}, test #{}): "
                        + "no known scale for test number {}",
                        result.getId(), reg.getId(), runningNumber, runningNumber);
                continue;
            }

            double percentage = legacyPoints.doubleValue() / divisor * 100.0;

            if (percentage < 0 || percentage > 100) {
                log.warn("Test result id={} converted to {}% from {} points "
                        + "(test #{}, divisor {}) — outside 0-100, not clamping",
                        result.getId(), percentage, legacyPoints, runningNumber, divisor);
            }

            result.setPercentage(percentage);
            result.setPoints(null);
            testResultRepository.saveAndFlush(result);
            converted++;
        }

        log.info("Test score migration complete: {} converted, {} skipped", converted, skipped);
    }
}
