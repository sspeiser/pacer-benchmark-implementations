package de.pacer.config;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;

/**
 * One-time migration that brings pre-existing course runs into the new
 * identity-bearing shape introduced by the course-run management spec.
 *
 * <p>Only the run's status is derived from existing data, and it is derived
 * purely from the run's own start/end dates: a run whose scheduled offering
 * period has already ended becomes {@code completed}, everything else becomes
 * {@code active}. The four identity attributes (semester, study program,
 * course level, instructor) are deliberately left unset so the run is flagged
 * "Needs review" until a person completes them through the edit form; no value
 * is fabricated from data that does not determine it. The existing free-text
 * title is untouched.
 *
 * <p>Runs automatically on application startup against the normal case: a
 * database that already holds data in the old shape. It is idempotent by
 * construction — only runs whose status is still unset are touched, so running
 * it a second time changes nothing observable, and it never re-grades,
 * clamps or deletes any recorded result, registration, enrollment or
 * participant.
 */
@Component
public class CourseRunStatusMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunStatusMigration.class);

    private final CourseRunRepository courseRunRepository;

    public CourseRunStatusMigration(CourseRunRepository courseRunRepository) {
        this.courseRunRepository = courseRunRepository;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        LocalDate today = LocalDate.now();
        List<CourseRun> runs = courseRunRepository.findAll();
        int updated = 0;
        for (CourseRun run : runs) {
            if (run.getStatus() != null && !run.getStatus().isBlank()) {
                continue;
            }
            String status = run.getEndDate().isBefore(today) ? "completed" : "active";
            run.setStatus(status);
            courseRunRepository.save(run);
            updated++;
        }
        if (updated > 0) {
            log.info("Course run status migration applied: set status on {} run(s).", updated);
        } else {
            log.info("Course run status migration: no runs needed a status; nothing to do.");
        }
    }
}
