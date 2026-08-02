package de.pacer.config;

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
 * One-time migration: populates {@code status} for pre-existing course runs.
 * <p>
 * Existing rows have {@code semester}, {@code studyProgram}, {@code courseLevel},
 * and {@code instructor} as null (identity attributes remain unknown).  Their
 * {@code status} is inferred from the end date:
 *   ended  -> "completed"
 *   future -> "active"
 * Runs already carrying a non-default value are left alone so the migration is
 * idempotent.
 */
@Component
public class CourseRunMigration implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunMigration.class);

    private final CourseRunRepository courseRunRepository;

    public CourseRunMigration(CourseRunRepository courseRunRepository) {
        this.courseRunRepository = courseRunRepository;
    }

    @Override
    @Transactional
    public void run(String... args) {
        List<CourseRun> runs = courseRunRepository.findAll();
        LocalDate today = LocalDate.now();
        int migrated = 0;

        for (CourseRun run : runs) {
            // Only touch rows whose status is still the default "active" — this keeps
            // the migration idempotent and safe to re-run.
            if (!"active".equals(run.getStatus())) {
                continue;
            }
            if (run.getEndDate() != null && run.getEndDate().isBefore(today)) {
                run.setStatus("completed");
                courseRunRepository.save(run);
                migrated++;
                log.info("[migration] Course run {} (ended {}) -> completed", run.getId(), run.getEndDate());
            }
        }

        log.info("[migration] Status migration touched {} / {} runs.", migrated, runs.size());
    }
}
