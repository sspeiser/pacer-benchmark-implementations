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
import java.time.LocalDate;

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
        migrateCourseRunStatuses();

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

    private void migrateCourseRunStatuses() {
        log.info("Migrating course run statuses...");
        List<CourseRun> runs = courseRunRepository.findAll();
        int updatedCount = 0;
        LocalDate now = LocalDate.now();

        for (CourseRun run : runs) {
            // Only migrate if the status is not one of our new explicit values,
            // or if it's null (which might happen for existing data).
            // Since we have a default "active", we need to be careful.
            // The spec says "assigns every pre-existing run a status...".
            // We can assume that if semester/studyProgram are null, it's an old run.
            if (run.getSemester() == null) {
                String newStatus = run.getEndDate().isBefore(now) ? "completed" : "active";
                if (!newStatus.equals(run.getStatus())) {
                    run.setStatus(newStatus);
                    updatedCount++;
                }
            }
        }
        courseRunRepository.saveAll(runs);
        log.info("Course run status migration complete. Updated: {}", updatedCount);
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
