package de.pacer.service;

import de.pacer.domain.*;
import de.pacer.repository.*;
import jakarta.annotation.PostConstruct;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.*;

@Service
public class MigrationService {
    private static final Logger log = LoggerFactory.getLogger(MigrationService.class);
    private static final String MIGRATION_ID = "points-to-percentage";

    private final TestResultRepository testResultRepository;
    private final JdbcTemplate jdbcTemplate;

    public MigrationService(TestResultRepository testResultRepository, JdbcTemplate jdbcTemplate) {
        this.testResultRepository = testResultRepository;
        this.jdbcTemplate = jdbcTemplate;
    }

    @PostConstruct
    @Transactional
    public void migratePointsToPercentage() {
        if (isMigrationApplied(MIGRATION_ID)) {
            return;
        }

        log.info("Running historical migration: points to percentage...");

        // Create marker table if it doesn't exist
        jdbcTemplate.execute("CREATE TABLE IF NOT EXISTS migration_history (id TEXT PRIMARY KEY, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)");

        List<TestResult> results = testResultRepository.findAllWithDetails();
        int convertedCount = 0;
        int warningCount = 0;

        for (TestResult result : results) {
            BigDecimal currentVal = result.getPercentage();
            if (currentVal == null) continue;

            // The value in DB is currently the old points
            double points = currentVal.doubleValue();

            Test test = result.getTestRegistration().getTest();
            int testNum = test.getRunningNumber();

            Integer divisor = getDivisorForTest(testNum);
            if (divisor == null) {
                log.warn("No scale known for test #{} (ID: {}). Leaving result unconverted.", testNum, result.getId());
                warningCount++;
                continue;
            }

            BigDecimal percentage = BigDecimal.valueOf(points)
                    .divide(BigDecimal.valueOf(divisor), 4, RoundingMode.HALF_UP)
                    .multiply(BigDecimal.valueOf(100))
                    .setScale(2, RoundingMode.HALF_UP);
            result.setPercentage(percentage);
            convertedCount++;
        }

        testResultRepository.saveAll(results);

        // Mark as applied
        jdbcTemplate.update("INSERT INTO migration_history (id) VALUES (?)", MIGRATION_ID);

        log.info("Migration complete. Converted {} results, encountered {} warnings.", convertedCount, warningCount);
    }

    private boolean isMigrationApplied(String id) {
        try {
            Integer count = jdbcTemplate.queryForObject("SELECT COUNT(*) FROM migration_history WHERE id = ?", Integer.class, id);
            return count != null && count > 0;
        } catch (Exception e) {
            // Table might not exist yet
            return false;
        }
    }

    private Integer getDivisorForTest(int testNum) {
        return switch (testNum) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }
}
