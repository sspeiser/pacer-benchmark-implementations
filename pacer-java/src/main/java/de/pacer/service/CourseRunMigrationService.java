package de.pacer.service;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;

/**
 * Migrates existing course runs to carry identity attributes and status.
 * Run once on startup; idempotent - running again changes nothing observable.
 */
@Service
public class CourseRunMigrationService {

    private final CourseRepository courseRepository;
    private final CourseRunRepository courseRunRepository;

    public CourseRunMigrationService(CourseRepository courseRepository,
                                     CourseRunRepository courseRunRepository) {
        this.courseRepository = courseRepository;
        this.courseRunRepository = courseRunRepository;
    }

    @Transactional
    public void migrateAllRuns() {
        LocalDate today = LocalDate.now();
        for (Course course : courseRepository.findAll()) {
            migrateRunsForCourse(course, today);
        }
    }

    private void migrateRunsForCourse(Course course, LocalDate today) {
        var runs = courseRunRepository.findUnmigratedByCourse(course);
        for (CourseRun run : runs) {
            // Assign status: Completed if end_date has passed, otherwise Active
            String status;
            if (run.getEndDate() != null && !run.getEndDate().isAfter(today)) {
                status = "completed";
            } else {
                status = "active";
            }
            run.setStatus(status);
            courseRunRepository.save(run);
        }
    }
}
