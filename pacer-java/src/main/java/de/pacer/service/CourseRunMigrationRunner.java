package de.pacer.service;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import jakarta.annotation.PostConstruct;
import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.LocalDate;
import java.util.List;

/**
 * One-time migration: sets status on pre-existing course runs that lack a status value.
 * - Runs whose end date has already passed get status "completed".
 * - Otherwise they get status "active".
 * Safe to run multiple times — only updates rows where status is NULL or empty.
 * Skips gracefully if the 'status' column does not exist (old database version).
 */
@Component
public class CourseRunMigrationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunMigrationRunner.class);

    private final CourseRunRepository courseRunRepository;
    private final javax.sql.DataSource dataSource;

    public CourseRunMigrationRunner(CourseRunRepository courseRunRepository,
                                    javax.sql.DataSource dataSource) {
        this.courseRunRepository = courseRunRepository;
        this.dataSource = dataSource;
    }

    @PostConstruct
    @Transactional
    public void migrate() {
        if (!hasStatusColumn()) {
            log.info("No 'status' column found on course_runs — skipping migration.");
            return;
        }

        try {
            List<CourseRun> runs = courseRunRepository.findAll();
            LocalDate today = LocalDate.now();
            int updated = 0;

            for (CourseRun run : runs) {
                String currentStatus = run.getStatus();
                if (currentStatus == null || currentStatus.isBlank()) {
                    // Set status based on whether the run's offering period has ended
                    if (run.getEndDate() != null && run.getEndDate().isBefore(today)) {
                        run.setStatus("completed");
                    } else {
                        run.setStatus("active");
                    }
                    courseRunRepository.save(run);
                    updated++;
                }
            }

            log.info("Course run migration: set status on {} runs.", updated);
        } catch (Exception e) {
            log.warn("Course run migration failed: {}", e.getMessage());
        }
    }

    private boolean hasStatusColumn() {
        try (Connection conn = dataSource.getConnection()) {
            DatabaseMetaData meta = conn.getMetaData();
            try (ResultSet columns = meta.getColumns(null, null, "course_runs", null)) {
                while (columns.next()) {
                    String colName = columns.getString("COLUMN_NAME");
                    if ("status".equals(colName)) {
                        return true;
                    }
                }
            }
        } catch (SQLException e) {
            log.warn("Could not check for 'status' column: {}", e.getMessage());
        }
        return false;
    }
}
