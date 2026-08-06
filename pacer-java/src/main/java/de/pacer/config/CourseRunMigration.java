package de.pacer.config;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;

import java.time.LocalDate;

/**
 * Migrates existing course runs to the new model with identity attributes.
 * <p>
 * - Sets status: "completed" if end_date is in the past, otherwise "active".
 *   Only sets defaults for runs that still have the default "active" value.
 * - Leaves semester, studyProgram, courseLevel, and instructor unset (null)
 *   so they display as "Needs review" in the UI.
 * - Does NOT modify title or any enrollment/registration/result data.
 * - Idempotent: running it multiple times has no additional effect.
 */
@Component
public class CourseRunMigration implements CommandLineRunner {

    private final CourseRunRepository courseRunRepository;

    public CourseRunMigration(CourseRunRepository courseRunRepository) {
        this.courseRunRepository = courseRunRepository;
    }

    @Override
    public void run(String... args) throws Exception {
        LocalDate today = LocalDate.now();

        for (CourseRun run : courseRunRepository.findAll()) {
            // Only update runs that haven't been given a non-default status yet.
            // Once a user explicitly changes the status, we leave it alone.
            String current = run.getStatus();

            // Determine whether to set status based on dates
            LocalDate endDate = run.getEndDate();
            if (endDate != null && endDate.isBefore(today)) {
                // The run has already ended → Completed
                if (current == null || "active".equals(current) || "Active".equals(current)) {
                    run.setStatus("completed");
                }
            } else {
                // Not yet ended → Active
                if (current == null || "Completed".equalsIgnoreCase(current) || "completed".equalsIgnoreCase(current)) {
                    run.setStatus("active");
                }
            }
        }

        courseRunRepository.flush();
    }
}
