package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

/**
 * Service for converting test result points to percentages.
 */
@Service("testResultMigrationService") // Named bean so CommandLineRunner/ApplicationListener can find it
public class TestResultMigrationService {

    private static final Logger logger = LoggerFactory.getLogger(TestResultMigrationService.class);

}


