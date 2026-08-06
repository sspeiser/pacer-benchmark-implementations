package de.pacer.service;

import de.pacer.domain.*;
import de.pacer.repository.*;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

@Component
public class MigrationService implements ApplicationRunner {
    private static final Logger log = LoggerFactory.getLogger(MigrationService.class);
    private static final String MIGRATION_NAME = "points-to-percentage";
    private static final String RUNS_IDENTITY_MIGRATION = "courseruns-identity";

    private final TestResultRepository testResultRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final MigrationLogRepository migrationLogRepository;
    private final CourseRunRepository courseRunRepository;

    public MigrationService(TestResultRepository testResultRepository,
                            TestRegistrationRepository testRegistrationRepository,
                            MigrationLogRepository migrationLogRepository,
                            CourseRunRepository courseRunRepository) {
        this.testResultRepository = testResultRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.migrationLogRepository = migrationLogRepository;
        this.courseRunRepository = courseRunRepository;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        applyPointsToPercentage();
        applyRunsIdentity();
    }

    private void applyPointsToPercentage() {
        if (migrationLogRepository.existsById(MIGRATION_NAME)) {
            log.info("Migration '{}' already applied, skipping.", MIGRATION_NAME);
            return;
        }

        log.info("Applying migration: points to percentage...");
        List<TestResult> results = testResultRepository.findAll();
        int updatedCount = 0;

        for (TestResult result : results) {
            if (result.getPercentage() == null) continue;

            TestRegistration reg = result.getTestRegistration();
            if (reg == null) continue;

            Test test = reg.getTest();
            if (test == null) continue;

            int runningNumber = test.getRunningNumber();
            double divisor = 0;
            if (runningNumber == 1 || runningNumber == 2 || runningNumber == 4 || runningNumber == 5) {
                divisor = 60.0;
            } else if (runningNumber == 3 || runningNumber == 6) {
                divisor = 30.0;
            }

            if (divisor == 0) {
                log.warn("TestResult ID {} on test #{} has no known scale. Leaving unconverted.", 
                        result.getId(), runningNumber);
                continue;
            }

            double oldPoints = result.getPercentage();
            double percentage = (oldPoints / divisor) * 100.0;

            if (percentage < 0 || percentage > 100) {
                log.warn("TestResult ID {} on test #{} converts to a value outside 0-100: {}. Storing it as is.", 
                        result.getId(), runningNumber, percentage);
            }

            result.setPercentage(percentage);
            testResultRepository.save(result);
            updatedCount++;
        }

        log.info("Migration '{}' completed. Updated {} records.", MIGRATION_NAME, updatedCount);
        migrationLogRepository.save(new MigrationLog(MIGRATION_NAME));
    }

    private void applyRunsIdentity() {
        if (migrationLogRepository.existsById(RUNS_IDENTITY_MIGRATION)) {
            log.info("Migration '{}' already applied, skipping.", RUNS_IDENTITY_MIGRATION);
            return;
        }

        log.info("Applying migration: course runs identity...");
        List<CourseRun> runs = courseRunRepository.findAll();
        int updatedCount = 0;
        java.time.LocalDate now = java.time.LocalDate.now();

        for (CourseRun run : runs) {
            String status = (run.getEndDate().isBefore(now)) ? "completed" : "active";
            run.setStatus(status);
            courseRunRepository.save(run);
            updatedCount++;
        }

        log.info("Migration '{}' completed. Updated {} records.", RUNS_IDENTITY_MIGRATION, updatedCount);
        migrationLogRepository.save(new MigrationLog(RUNS_IDENTITY_MIGRATION));
    }
}
