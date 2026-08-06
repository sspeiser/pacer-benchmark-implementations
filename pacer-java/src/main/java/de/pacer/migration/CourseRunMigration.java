package de.pacer.migration;

import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseRunStatus;
import de.pacer.repository.CourseRunRepository;
import jakarta.annotation.PostConstruct;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;

@Service
public class CourseRunMigration {
    private static final Logger log = LoggerFactory.getLogger(CourseRunMigration.class);
    private final CourseRunRepository repository;

    public CourseRunMigration(CourseRunRepository repository) {
        this.repository = repository;
    }

    @PostConstruct
    @Transactional
    public void migrate() {
        log.info("Running CourseRun migration...");
        List<CourseRun> runs = repository.findAll();
        LocalDate now = LocalDate.now();
        boolean changed = false;

        for (CourseRun run : runs) {
            if (run.getStatus() == null) {
                CourseRunStatus status = (run.getEndDate().isBefore(now)) 
                    ? CourseRunStatus.completed 
                    : CourseRunStatus.active;
                run.setStatus(status);
                changed = true;
            }
        }

        if (changed) {
            repository.saveAll(runs);
            log.info("CourseRun migration completed and changes saved.");
        } else {
            log.info("No CourseRun migration needed.");
        }
    }
}
