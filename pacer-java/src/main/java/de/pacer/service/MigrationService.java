package de.pacer.service;

import de.pacer.domain.*;
import de.pacer.repository.*;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;

@Service
public class MigrationService implements ApplicationRunner {
    private static final Logger log = LoggerFactory.getLogger(MigrationService.class);

    private final TestResultRepository testResultRepository;
    private final TestRegistrationRepository registrationRepository;
    private final CourseRunRepository courseRunRepository;

    public MigrationService(TestResultRepository testResultRepository, TestRegistrationRepository registrationRepository, CourseRunRepository courseRunRepository) {
        this.testResultRepository = testResultRepository;
        this.registrationRepository = registrationRepository;
        this.courseRunRepository = courseRunRepository;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        log.info("Running course run status migration...");
        List<CourseRun> runs = courseRunRepository.findAll();
        int runMigratedCount = 0;
        LocalDate today = LocalDate.now();

        for (CourseRun run : runs) {
            // Migration: COMPLETED if end date < today, else ACTIVE.
            // Since we want it to be idempotent and not overwrite manual changes,
            // but the spec says "every pre-existing run must be brought into the new shape",
            // usually this means applying it once.
            // However, for idempotency in a simple way: if status is already set by user, we might skip?
            // But wait, the identity attributes are unset (Needs review).
            // Let's assume for now we just apply the rule to all runs that were created before this migration.
            // Actually, simpler: "assigns every pre-existing run a status of Completed if its scheduled offering period has already ended, otherwise Active".
            // To be idempotent: only set if it hasn't been manually changed?
            // The spec says "running it a second time changes nothing observable".
            // If we always apply the rule based on dates, then as soon as today > endDate, it becomes COMPLETED.
            // But wait, is that what idempotency means here? Or does it mean once migrated, it stays?
            // "a rule that is a pure function of the run's existing start and end dates".
            // This implies if we run it again tomorrow, and today has passed endDate, it will still be COMPLETED.
            // If today was before endDate and now it's after, it should change to COMPLETED?
            // Usually "migration" means a one-time transition.
            // But let's follow the "pure function of dates" part.

            CourseRunStatus targetStatus = run.getEndDate().isBefore(today) ? CourseRunStatus.COMPLETED : CourseRunStatus.ACTIVE;
            if (run.getStatus() != targetStatus) {
                run.setStatus(targetStatus);
                courseRunRepository.save(run);
                runMigratedCount++;
            }
        }
        log.info("Course run status migration complete. Migrated: {}", runMigratedCount);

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
