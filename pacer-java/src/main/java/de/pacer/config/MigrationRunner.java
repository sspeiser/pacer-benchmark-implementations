package de.pacer.config;

import de.pacer.service.CourseRunMigrationService;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Component;

/**
 * Runs the course-run migration on application startup.
 */
@Component
public class MigrationRunner {

    private final CourseRunMigrationService migrationService;
    private boolean migrated = false;

    public MigrationRunner(CourseRunMigrationService migrationService) {
        this.migrationService = migrationService;
    }

    @EventListener(ApplicationReadyEvent.class)
    public void run() {
        if (!migrated) {
            migrationService.migrateAllRuns();
            migrated = true;
        }
    }
}
