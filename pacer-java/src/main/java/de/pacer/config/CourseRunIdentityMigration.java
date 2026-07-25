package de.pacer.config;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.util.List;

// One-time historical migration: pre-existing course runs have no status yet
// (the column was added by this change). Assigns "completed" if the run's
// scheduled offering period has already ended, otherwise "active". The four
// identity attributes (semester, study program, course level, instructor) are
// deliberately left unset ("Needs review") since nothing in the existing data
// determines them. Only touches rows that still have status = NULL, so it is
// idempotent and safe against a database that already has status set.
@Component
public class CourseRunIdentityMigration implements ApplicationRunner {

    private final CourseRunRepository courseRunRepository;

    public CourseRunIdentityMigration(CourseRunRepository courseRunRepository) {
        this.courseRunRepository = courseRunRepository;
    }

    @Override
    public void run(ApplicationArguments args) {
        LocalDate today = LocalDate.now();
        List<CourseRun> runs = courseRunRepository.findByStatusIsNull();
        for (CourseRun run : runs) {
            run.setStatus(run.getEndDate().isBefore(today) ? "completed" : "active");
            courseRunRepository.save(run);
        }
    }
}
