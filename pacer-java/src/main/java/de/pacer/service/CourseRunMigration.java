package de.pacer.service;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import jakarta.annotation.PostConstruct;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;

/**
 * Migrates pre-existing course runs to the new shape with status field.
 * Sets status to "completed" if end_date has passed, otherwise "active".
 * Does not alter any other data (semester, studyProgram, courseLevel, instructor).
 */
@Service
public class CourseRunMigration {

    private final CourseRunRepository courseRunRepository;

    public CourseRunMigration(CourseRunRepository courseRunRepository) {
        this.courseRunRepository = courseRunRepository;
    }

    @PostConstruct
    @Transactional
    public void migrate() {
        LocalDate today = LocalDate.now();
        List<CourseRun> runs = courseRunRepository.findAll();
        boolean changed = false;
        for (CourseRun run : runs) {
            String status = run.getStatus();
            if (status == null || status.isBlank()) {
                // Set status based on end date
                LocalDate endDate = run.getEndDate();
                if (endDate != null && !endDate.isAfter(today)) {
                    run.setStatus("completed");
                } else {
                    run.setStatus("active");
                }
                changed = true;
            }
        }
        if (changed) {
            courseRunRepository.saveAll(runs);
        }
    }
}
