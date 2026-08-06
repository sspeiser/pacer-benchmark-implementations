package de.pacer.domain;

import jakarta.annotation.PostConstruct;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.util.List;

/**
 * Migrates existing course runs to the new schema:
 * - Sets status to "completed" if endDate is before today, otherwise "active".
 * - Leaves semester, studyProgram, courseLevel, and instructor null (Needs review).
 * - Preserves all existing data (title, dates, enrollments, test registrations/results).
 * Idempotent: running again changes nothing.
 */
@Component
public class CourseRunMigration {

    private final de.pacer.repository.CourseRunRepository courseRunRepository;

    public CourseRunMigration(de.pacer.repository.CourseRunRepository courseRunRepository) {
        this.courseRunRepository = courseRunRepository;
    }

    @PostConstruct
    public void migrate() {
        List<CourseRun> runs = courseRunRepository.findAll();
        for (CourseRun run : runs) {
            // Only migrate runs that have no status set yet (unmigrated state).
            // Once a run has status, it was already migrated.
            if ("active".equals(run.getStatus()) && run.getSemester() == null 
                    && run.getStudyProgram() == null && run.getCourseLevel() == null) {
                LocalDate endDate = run.getEndDate();
                if (endDate != null && endDate.isBefore(LocalDate.now())) {
                    run.setStatus("completed");
                } else {
                    run.setStatus("active");
                }
            }
        }
    }
}
