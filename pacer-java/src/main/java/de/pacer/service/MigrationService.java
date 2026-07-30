package de.pacer.service;

import de.pacer.domain.*;
import de.pacer.repository.*;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

@Service
public class MigrationService implements ApplicationRunner {
    private static final Logger log = LoggerFactory.getLogger(MigrationService.class);

    private final TestResultRepository testResultRepository;
    private final TestRegistrationRepository registrationRepository;

    public MigrationService(TestResultRepository testResultRepository, TestRegistrationRepository registrationRepository) {
        this.testResultRepository = testResultRepository;
        this.registrationRepository = registrationRepository;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        log.info("Running test result points -> percentage migration...");

        List<TestResult> allResults = testResultRepository.findAll();
        int migratedCount = 0;

        for (TestResult result : allResults) {
            if (result.getPercentage() == null && result.getPoints() != null) {
                if (migrateResult(result)) {
                    migratedCount++;
                }
            }
        }

        log.info("Migration complete. Migrated: {}", migratedCount);
    }

    private boolean migrateResult(TestResult result) {
        TestRegistration reg = result.getTestRegistration();
        if (reg == null) {
            log.warn("TestResult {} has no registration; skipping.", result.getId());
            return false;
        }

        Test test = reg.getTest();
        if (test == null) {
            log.warn("TestRegistration {} has no test; skipping.", reg.getId());
            return false;
        }

        int runningNumber = test.getRunningNumber();
        int divisor = 0;

        if (runningNumber >= 1 && runningNumber <= 6) {
            if (runningNumber == 3 || runningNumber == 6) {
                divisor = 30;
            } else {
                divisor = 60;
            }
        }

        if (divisor == 0) {
            log.warn("Test {} has unknown scale (number {}). Leaving unconverted.", test.getTitle(), runningNumber);
            return false;
        }

        double points = result.getPoints();
        double percentage = (points / divisor) * 100.0;

        if (percentage < 0 || percentage > 100) {
            log.warn("Result for test {} is outside [0, 100] range: {} pts -> {}%. Storing as is.",
                test.getTitle(), points, percentage);
        }

        result.setPercentage(percentage);
        testResultRepository.save(result);
        return true;
    }
}
