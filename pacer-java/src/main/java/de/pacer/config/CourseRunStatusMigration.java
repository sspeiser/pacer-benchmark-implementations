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
 * Migration introducing the course-run status to databases that predate it.
 *
 * <p>Every pre-existing run is assigned a status purely from its own start/end
 * dates: a run whose scheduled offering period has already ended becomes
 * {@code completed}, everything else becomes {@code active}. The four identity
 * attributes (semester, study program, course level, instructor) are left
 * unset — the migration fabricates no value — so pre-existing runs surface
 * with a "Needs review" indicator until a person completes them through the
 * edit form.
 *
 * <p>Runs automatically on application startup, after Hibernate has added the
 * new columns (ddl-auto=update). It is idempotent: it only fills runs whose
 * status is still unset, so running it a second time changes nothing. It never
 * touches results, registrations, enrollments or participants.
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
            if (run.getStatus() == null || run.getStatus().isBlank()) {
                boolean ended = run.getEndDate() != null && run.getEndDate().isBefore(today);
                run.setStatus(ended ? "completed" : "active");
                courseRunRepository.save(run);
                updated++;
            }
        }
        log.info("Course run status migration applied: assigned status to {} run(s).", updated);
    }
}
