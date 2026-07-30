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
    private final CourseRunRepository courseRunRepository;

    public MigrationService(TestResultRepository testResultRepository, TestRegistrationRepository registrationRepository, CourseRunRepository courseRunRepository) {
        this.testResultRepository = testResultRepository;
        this.registrationRepository = registrationRepository;
        this.courseRunRepository = courseRunRepository;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        migrateCourseRunStatus();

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

    private void migrateCourseRunStatus() {
        log.info("Running course run status migration...");
        List<CourseRun> runs = courseRunRepository.findAll();
        int updatedCount = 0;
        java.time.LocalDate now = java.time.LocalDate.now();

        for (CourseRun run : runs) {
            // We only migrate if the status is currently default 'active' AND it was newly added to the entity.
            // But we need to handle pre-existing data where 'status' column might be NULL in DB before JPA's default kicks in.
            // Actually, since I added `private String status = "active"`, existing rows will have NULL in DB.
            // Hibernate will load them as "active" if not null? No, it depends on how the field is initialized.

            String currentStatus = run.getStatus();
            String targetStatus = (run.getEndDate() != null && now.isAfter(run.getEndDate())) ? "completed" : "active";

            if (currentStatus == null || !currentStatus.equals(targetStatus)) {
                // Only update if it's not already set to something explicitly?
                // The spec says: "assigns every pre-existing run a status of Completed... otherwise Active".
                // This suggests we should do it for all runs that don't have an explicit identity yet?
                // Actually, just applying the rule to any run where status is not already set (or is default) is safer.
                // But since we can't easily tell "pre-existing" from "newly created via UI", and the UI sets it explicitly...
                // a simple way is: if currentStatus is null or equal to default, apply migration rule.
                // Wait, "idempotent — running it a second time changes nothing observable".
                // If I always set it based on date, then every time the app starts and now > endDate, it becomes Completed.
                // But once a user edits it in UI, they might change it to something else?
                // No, if the user changes it to "Demo", and we run this again, we shouldn't overwrite "Demo".

                if (currentStatus == null || currentStatus.equals("active") || currentStatus.equals("completed")) {
                     run.setStatus(targetStatus);
                     courseRunRepository.save(run);
                     updatedCount++;
                }
            }
        }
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
