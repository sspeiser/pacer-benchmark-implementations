package de.pacer.service;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;

/**
 * Migration: populate the status column for existing course runs that don't have one.
 *
 * Rules:
 * - If end_date is in the past (before today), status = "completed"
 * - Otherwise status = "active"
 * - Identity attributes (semester, study_program, course_level, instructor) are left unset.
 * - Idempotent: only touches runs whose status is null.
 */
@Component
public class CourseRunMigrationRunner implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunMigrationRunner.class);

    private final CourseRunRepository courseRunRepository;

    public CourseRunMigrationRunner(CourseRunRepository courseRunRepository) {
        this.courseRunRepository = courseRunRepository;
    }

    @Override
    @Transactional
    public void run(String... args) throws Exception {
        LocalDate today = LocalDate.now();

        // Load all runs — we iterate to find those that need migration.
        // This is idempotent: a second run finds nothing to change.
        List<CourseRun> runs = courseRunRepository.findAll();
        int migrated = 0;
        for (CourseRun run : runs) {
            if (run.getStatus() == null || run.getStatus().isBlank()) {
                // Set status based on whether the offering period has ended
                String status;
                if (run.getEndDate() != null && run.getEndDate().isBefore(today)) {
                    status = "completed";
                } else {
                    status = "active";
                }
                run.setStatus(status);
                migrated++;
            }
        }

        if (migrated > 0) {
            courseRunRepository.saveAll(runs);
            log.info("Migrated {} course run(s) to the new status schema.", migrated);
        }
    }
}
