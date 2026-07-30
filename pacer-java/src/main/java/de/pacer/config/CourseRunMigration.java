package de.pacer.config;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import jakarta.persistence.EntityManager;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.util.List;

/**
 * Migration: sets status on pre-existing course runs.
 * - Completed if endDate is in the past (before today)
 * - Active otherwise
 * Leaves identity attributes (semester, studyProgram, courseLevel, instructor) unset.
 * Idempotent: re-running changes nothing observable.
 */
@Component
public class CourseRunMigration implements CommandLineRunner {

    private final EntityManager em;

    public CourseRunMigration(EntityManager em) {
        this.em = em;
    }

    @Override
    public void run(String... args) {
        List<CourseRun> runs = em.createQuery("SELECT r FROM CourseRun r", CourseRun.class).getResultList();
        LocalDate today = LocalDate.now();
        for (CourseRun run : runs) {
            if (run.getStatus() == null) {
                String newStatus = "active";
                if (run.getEndDate() != null && run.getEndDate().isBefore(today)) {
                    newStatus = "completed";
                }
                run.setStatus(newStatus);
            }
        }
    }
}
