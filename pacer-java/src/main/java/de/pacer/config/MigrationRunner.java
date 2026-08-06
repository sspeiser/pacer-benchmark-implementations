package de.pacer.config;

import de.pacer.service.TestResultMigration;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

@Component
public class MigrationRunner implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(MigrationRunner.class);

    private final TestResultMigration migration;

    public MigrationRunner(TestResultMigration migration) {
        this.migration = migration;
    }

    @Override
    public void run(ApplicationArguments args) throws Exception {
        try {
            migration.migrate();
        } catch (Exception e) {
            log.error("Error during test-result migration: {}", e.getMessage(), e);
        }
    }
}
