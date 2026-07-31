package de.pacer.service;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import jakarta.annotation.PostConstruct;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;

/**
 * Migration service that brings pre-existing course runs into the new shape.
 * On startup, sets the status of every run whose status is null:
 * - "completed" if the run's end date has already passed
 * - "active" otherwise
 * Identity attributes (semester, studyProgram, courseLevel, instructorUser) are left unset.
 * Idempotent: runs only affect rows where status IS NULL.
 */
@Service
public class CourseRunMigrationService {

    private final CourseRunRepository courseRunRepository;

    public CourseRunMigrationService(CourseRunRepository courseRunRepository) {
        this.courseRunRepository = courseRunRepository;
    }

    @PostConstruct
    @Transactional
    public void migrateExistingRuns() {
        List<CourseRun> runs = courseRunRepository.findAll();
        LocalDate today = LocalDate.now();
        int updated = 0;
        for (CourseRun run : runs) {
            if (run.getStatus() == null || run.getStatus().isBlank()) {
                // Determine status from end date
                boolean ended = run.getEndDate() != null && !run.getEndDate().isAfter(today);
                run.setStatus(ended ? "completed" : "active");
                courseRunRepository.save(run);
                updated++;
            }
        }
    }
}
