package de.pacer.service;

import de.pacer.domain.Test;
import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.repository.TestRepository;
import de.pacer.repository.TestRegistrationRepository;
import de.pacer.repository.TestResultRepository;
import jakarta.annotation.PostConstruct;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Idempotent migration service that converts historical test scores from raw point values
 * to percentage values (0-100). The divisor is determined by the test's runningNumber:
 * <ul>
 *   <li>Tests 1, 2, 4, 5 → divide by 60</li>
 *   <li>Tests 3, 6 → divide by 30</li>
 * </ul>
 * <p>
 * Unmapped running numbers and out-of-bounds results are preserved unconverted but logged
 * for review. Null scores remain null.
 */
@Service
public class TestPointsMigrationService {

    private static final Logger log = LoggerFactory.getLogger(TestPointsMigrationService.class);

    /** Maximum raw points divisor mapping by test running number. */
    private static final Map<Integer, Double> DIVISOR_BY_RUNNING_NUMBER = new LinkedHashMap<>(Map.of(
            1, 60.0,
            2, 60.0,
            4, 60.0,
            5, 60.0,
            3, 30.0,
            6, 30.0
    ));

    private final TestResultRepository testResultRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestRepository testRepository;

    public TestPointsMigrationService(TestResultRepository testResultRepository,
                                      TestRegistrationRepository testRegistrationRepository,
                                      TestRepository testRepository) {
        this.testResultRepository = testResultRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.testRepository = testRepository;
    }

    /**
     * Run the idempotent migration on application startup.
     */
    @PostConstruct
    @Transactional
    public void migrate() {
        log.info("Starting test points → percentage migration...");

        // Build a lookup: registrationId → runningNumber
        List<TestRegistration> registrations = testRegistrationRepository.findAll();
        Map<Long, Integer> regIdToRunningNumber = new LinkedHashMap<>();
        for (TestRegistration reg : registrations) {
            Test test = testRepository.findById(reg.getTest().getId())
                    .orElse(null);
            if (test != null) {
                regIdToRunningNumber.put(reg.getId(), test.getRunningNumber());
            }
        }

        // Migrate results that have non-null points
        List<TestResult> allResults = testResultRepository.findAll();
        int convertedCount = 0;
        int unmappedCount = 0;
        int oobSkippedCount = 0;
        int nullSkippedCount = 0;

        for (TestResult result : allResults) {
            // Skip null scores – they stay null and represent unrecorded results
            if (result.getPoints() == null) {
                nullSkippedCount++;
                continue;
            }

            Integer runningNumber = regIdToRunningNumber.get(result.getTestRegistration().getId());
            
            // If we can't determine the running number, skip and log for review
            if (runningNumber == null) {
                unmappedCount++;
                log.warn("Migration skipped: result id={} (registration id={}) has no mappable running number",
                        result.getId(), result.getTestRegistration().getId());
                continue;
            }

            // If this running number is not in our divisor map, skip for review
            Double divisor = DIVISOR_BY_RUNNING_NUMBER.get(runningNumber);
            if (divisor == null) {
                unmappedCount++;
                log.warn("Migration skipped: result id={} has unmapped running_number={} " +
                        "(not in 1-6 range with known divisors)",
                        result.getId(), runningNumber);
                continue;
            }

            double percentage = (result.getPoints() / divisor) * 100.0;

            // If the resulting percentage is outside 0-100 range, preserve raw value but log
            if (percentage < 0 || percentage > 100) {
                oobSkippedCount++;
                log.warn("Migration skipped: result id={} would produce out-of-bounds percentage {} " +
                        "(raw={}, running_number={}, divisor={}). Preserved unconverted.",
                        result.getId(), percentage, result.getPoints(), runningNumber, divisor);
                continue;
            }

            // Clamp very small floating-point deviations at 0/100 to keep clean data
            if (percentage < 0.0) percentage = 0.0;
            if (percentage > 100.0) percentage = 100.0;

            result.setPoints(percentage);
            convertedCount++;
        }

        testResultRepository.saveAll(allResults);

        log.info("Migration complete: {} converted, {} unmapped/skipped for review, " +
                        "{} out-of-bounds preserved, {} null scores skipped",
                convertedCount, unmappedCount, oobSkippedCount, nullSkippedCount);
    }
}
