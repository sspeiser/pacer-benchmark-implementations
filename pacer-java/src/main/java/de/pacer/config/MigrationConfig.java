package de.pacer.config;

import de.pacer.service.TestResultMigrationService;
import org.springframework.boot.CommandLineRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
public class MigrationConfig {

    @Bean
    public CommandLineRunner migrationRunner(TestResultMigrationService migrationService) {
        return args -> migrationService.migratePointsToPercentage();
    }
}
