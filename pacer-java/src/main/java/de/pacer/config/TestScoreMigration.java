package de.pacer.config;

import de.pacer.domain.Test;
import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.repository.TestRepository;
import de.pacer.repository.TestResultRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

@Configuration
public class TestScoreMigration {

    private static final Logger log = LoggerFactory.getLogger(TestScoreMigration.class);

    @Bean
    CommandLineRunner migrateTestScores(
            JdbcTemplate jdbcTemplate,
            TestRepository testRepository,
            TestResultRepository testResultRepository) {
        return args -> {
            log.info("Starting test score migration...");
            
            // Build lookup of test_id -> divisor based on running_number
            List<Test> tests = testRepository.findAll();
            Map<Long, Integer> testIdToDivisor = new HashMap<>();
            
            for (Test test : tests) {
                int runningNumber = test.getRunningNumber();
                Integer divisor = getDivisorForTest(runningNumber);
                if (divisor != null) {
                    testIdToDivisor.put(test.getId(), divisor);
                } else {
                    log.warn("Test {} has unknown running_number {}, will not be migrated", 
                            test.getId(), runningNumber);
                }
            }
            
            // Check if score column exists, create it if needed
            Integer scoreExists = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name='score'", 
                Integer.class);
            
            boolean needsScoreColumnAdd = (scoreExists == null || scoreExists == 0);
            if (needsScoreColumnAdd) {
                log.info("Adding 'score' column to test_results table...");
                jdbcTemplate.execute("ALTER TABLE test_results ADD COLUMN score REAL");
            }
            
            // Check if points column exists (for migration compatibility with old schema)
            Integer pointsExists = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name='points'", 
                Integer.class);
            
            boolean hasPointsColumn = (pointsExists != null && pointsExists > 0);
            
            // If we have the old 'points' column, migrate from it to score
            if (hasPointsColumn) {
                // Find all results that need migration using direct SQL join
                List<Map<String, Object>> rawResults = jdbcTemplate.queryForList(
                    "SELECT tr.id, tr.points, t.running_number " +
                    "FROM test_results tr " +
                    "JOIN test_registrations trg ON tr.test_registration_id = trg.id " +
                    "JOIN tests t ON trg.test_id = t.id"
                );
                
                int migrated = 0;
                int skippedNull = 0;
                int warnings = 0;
                
                for (Map<String, Object> row : rawResults) {
                    Long resultId = ((Number) row.get("id")).longValue();
                    Integer points = (Integer) row.get("points");
                    Integer runningNumber = (Integer) row.get("running_number");
                    
                    // Skip if already has score (migrated or entered as percentage)
                    Double existingScore = jdbcTemplate.queryForObject(
                        "SELECT score FROM test_results WHERE id = ?", 
                        Double.class, resultId);
                    
                    if (existingScore != null) {
                        skippedNull++;
                        continue;
                    }
                    
                    // Skip if points is null (not graded yet)
                    if (points == null) {
                        skippedNull++;
                        continue;
                    }
                    
                    Integer divisor = getDivisorForTest(runningNumber);
                    if (divisor == null || divisor == 0) {
                        warnings++;
                        log.warn("TestResult {} has test with running_number {}, no divisor defined", 
                                resultId, runningNumber);
                        continue;
                    }
                    
                    double percentage = points.doubleValue() / divisor * 100.0;
                    
                    // Update the score column directly via JDBC
                    jdbcTemplate.update(
                        "UPDATE test_results SET score = ? WHERE id = ?", 
                        percentage, resultId);
                    
                    migrated++;
                }
                
                log.info("Test score migration completed. Migrated: {}, Skipped (null/already done): {}, Warnings: {}", 
                        migrated, skippedNull, warnings);
            } else {
                log.info("No 'points' column found - skipping points-to-score migration.");
            }
        };
    }

    private Integer getDivisorForTest(int runningNumber) {
        // Tests 1,2,4,5 -> divisor 60; tests 3,6 -> divisor 30
        if (runningNumber >= 1 && runningNumber <= 6) {
            return switch (runningNumber) {
                case 1, 2, 4, 5 -> 60;
                case 3, 6 -> 30;
                default -> null;
            };
        }
        return null;
    }
}
