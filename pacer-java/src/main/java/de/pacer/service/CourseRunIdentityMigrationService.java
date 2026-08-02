package de.pacer.service;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;

/**
 * One-time migration: assigns every pre-existing run a status of Completed or Active
 * based on its end date. Identity attributes (semester, study_program, course_level,
 * instructor) are left unset so the run starts with "Needs review" in the UI.
 * <p>
 * Idempotent: runs whose status is already set are skipped.
 */
@Service
public class CourseRunIdentityMigrationService {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigrationService.class);

    private final CourseRunRepository courseRunRepository;

    public CourseRunIdentityMigrationService(CourseRunRepository courseRunRepository) {
        this.courseRunRepository = courseRunRepository;
    }

    @EventListener(ApplicationReadyEvent.class)
    @Transactional
    public void migrate() {
        List<CourseRun> allRuns = courseRunRepository.findAll();
        int updated = 0;
        int skipped = 0;
        LocalDate today = LocalDate.now();

        for (CourseRun run : allRuns) {
            String currentStatus = run.getStatus();
            if (currentStatus != null && !currentStatus.isBlank()) {
                skipped++;
                continue;
            }

            // Status based purely on whether the run's end date has passed
            if (run.getEndDate() != null && run.getEndDate().isBefore(today)) {
                run.setStatus("completed");
            } else {
                run.setStatus("active");
            }
            courseRunRepository.saveAndFlush(run);
            updated++;
        }

        log.info("Course run identity migration complete: {} updated, {} skipped", updated, skipped);
    }
}
