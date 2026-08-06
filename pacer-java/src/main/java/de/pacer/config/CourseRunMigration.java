package de.pacer.config;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;
import java.time.LocalDate;

@Component
public class CourseRunMigration implements CommandLineRunner {
    private final CourseRunRepository runs;
    public CourseRunMigration(CourseRunRepository runs) { this.runs = runs; }
    @Override @Transactional
    public void run(String... args) {
        for (CourseRun run : runs.findAll()) {
            if (run.getStatus() == null || run.getStatus().isBlank()) {
                run.setStatus(run.getEndDate() != null && run.getEndDate().isBefore(LocalDate.now()) ? "completed" : "active");
                runs.save(run);
            }
        }
    }
}
