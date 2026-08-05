package de.pacer.service;

import de.pacer.domain.*;
import de.pacer.repository.*;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;

@Component
public class CourseRunIdentityMigration implements ApplicationRunner {
    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);
    private static final String MIGRATION_NAME = "courserun-identity";

    private final CourseRunRepository courseRunRepository;
    private final MigrationLogRepository migrationLogRepository;

    public CourseRunIdentityMigration(CourseRunRepository courseRunRepository,
                                     MigrationLogRepository migrationLogRepository) {
        this.courseRunRepository = courseRunRepository;
        this.migrationLogRepository = migrationLogRepository;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        if (migrationLogRepository.existsById(MIGRATION_NAME)) {
            log.info("Migration '{}' already applied, skipping.", MIGRATION_NAME);
            return;
        }

        log.info("Applying migration: course run identity attributes...");
        List<CourseRun> runs = courseRunRepository.findAll();
        int updatedCount = 0;
        LocalDate now = LocalDate.now();

        for (CourseRun run : runs) {
            // A pre-existing run might already have a status if it was created via the new UI
            // but we should only migrate those that weren't set explicitly or were legacy.
            // However, the spec says "every pre-existing run must be brought into the new shape"
            // and defines the rule for assigning status based on dates.
            
            // Actually, if it was created with the NEW system, it already has a status (default 'active').
            // But how do we know if it's "pre-existing"? 
            // Usually, a migration run once. If someone already used the UI to create a run, 
            // that run might have its identity attributes set.
            
            // The spec says: "assigns every pre-existing run a status... leaves the four identity attributes unset".
            // This suggests it applies to records that existed before this migration.
            
            // If we just apply this rule to ALL runs, we might overwrite someone who just created an 'active' run 
            // and set it as something else.
            
            // Let's assume "pre-existing" are those where identity attributes are NULL.
            if (run.getSemester() == null && run.getStudyProgram() == null && run.getCourseLevel() == null && run.getInstructor() == null) {
                String status = (run.getEndDate().isBefore(now)) ? "completed" : "active";
                run.setStatus(status);
                courseRunRepository.save(run);
                updatedCount++;
            }
        }

        log.info("Migration '{}' completed. Updated {} records.", MIGRATION_NAME, updatedCount);
        migrationLogRepository.save(new MigrationLog(MIGRATION_NAME));
    }
}
