package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * Migrates test results from points to percentage scores on application startup.
 * 
 * Migration rules:
 * - Tests with running_number 1,2,4,5 have divisor 60 (tests are sequenced by running_number)
 * - Tests with running_number 3,6 have divisor 30
 * - Null points stay null (not yet graded)
 * - Test numbers outside 1-6 are left unconverted with a warning printed to stdout
 */
@Component
public class TestResultMigration {

    private static final Logger log = LoggerFactory.getLogger(TestResultMigration.class);
    private final JdbcTemplate jdbcTemplate;

    public TestResultMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @EventListener(ApplicationReadyEvent.class)
    public void migrate() {
        // Check if migration is needed by checking for points column with data
        Integer countWithPoints = 0;
        boolean hasPointsColumn = false;
        
        try {
            countWithPoints = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM test_results WHERE points IS NOT NULL", 
                Integer.class
            );
            hasPointsColumn = true;
        } catch (Exception e) {
            // Points column doesn't exist - migration already done or never had data
            log.info("No 'points' column found, checking if already migrated...");
            
            try {
                Integer countWithScore = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM test_results WHERE score IS NOT NULL", 
                    Integer.class
                );
                log.info("Found {} results with score values - migration likely complete", 
                        countWithScore != null ? countWithScore : 0);
            } catch (Exception ex) {
                log.debug("No 'score' column found either");
            }
            return;
        }

        if (!hasPointsColumn || countWithPoints == null || countWithPoints == 0) {
            log.info("Test results table empty or no points to migrate");
            return;
        }

        log.info("Migrating {} test results from points to percentage", countWithPoints);

        // Check for any test numbers outside 1-6 (unknown scale) - report but don't convert
        String checkUnknownSql = """
            SELECT t.running_number, COUNT(*) as cnt
            FROM test_results tr
            JOIN test_registrations reg ON tr.test_registration_id = reg.id
            JOIN tests t ON reg.test_id = t.id
            WHERE tr.points IS NOT NULL AND (t.running_number < 1 OR t.running_number > 6)
            GROUP BY t.running_number
            """;

        try {
            jdbcTemplate.query(checkUnknownSql, rs -> {
                while (rs.next()) {
                    int testNum = rs.getInt("running_number");
                    int cnt = rs.getInt("cnt");
                    System.out.println("WARNING: Found " + cnt + 
                        " results with unknown test running_number=" + testNum + 
                        ". These will NOT be converted as divisor is unknown.");
                }
            });
        } catch (Exception e) {
            // No unknown tests or query failed - continue anyway
        }

        // Check if score column exists and has data (already migrated)
        boolean alreadyMigrated = false;
        try {
            Integer countWithScore = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM test_results WHERE score IS NOT NULL", 
                Integer.class
            );
            if (countWithScore != null && countWithScore > 0) {
                log.info("Found {} results with existing score values - checking migration status", countWithScore);
                alreadyMigrated = true;
            }
        } catch (Exception e) {
            // No score column yet
        }

        if (alreadyMigrated && hasPointsColumn) {
            log.info("Both points and score exist with data - copying from points to score");
            copyAndConvertFromPoints();
            return;
        }

        if (alreadyMigrated) {
            log.info("Skipping migration - score column already has data");
            return;
        }

        // Try to rename points -> score 
        boolean renameSuccess = false;
        try {
            jdbcTemplate.execute("ALTER TABLE test_results RENAME COLUMN points TO score");
            log.info("Renamed column from 'points' to 'score'");
            renameSuccess = true;
        } catch (Exception e) {
            // Column might already be renamed, or score was created by Hibernate
            log.debug("Column rename failed: {}", e.getMessage());
        }

        if (renameSuccess) {
            // After rename, score contains the original integer points value - convert to percentage
            performConversion();
        } else {
            // Copy and convert from points to score in one step (since score was created separately by Hibernate)
            copyAndConvertFromPoints();
        }

        log.info("Test result migration completed");
    }

    private void performConversion() {
        // Tests with running_number 1,2,4,5 use divisor 60
        String convertDivisor60 = """
            UPDATE test_results tr
            SET score = CAST(score AS REAL) / 60.0 * 100.0
            WHERE EXISTS (
                SELECT 1 FROM test_registrations reg
                JOIN tests t ON reg.test_id = t.id
                WHERE reg.id = tr.test_registration_id AND t.running_number IN (1, 2, 4, 5)
            ) AND score IS NOT NULL
            """;

        // Tests with running_number 3,6 use divisor 30  
        String convertDivisor30 = """
            UPDATE test_results tr
            SET score = CAST(score AS REAL) / 30.0 * 100.0
            WHERE EXISTS (
                SELECT 1 FROM test_registrations reg
                JOIN tests t ON reg.test_id = t.id
                WHERE reg.id = tr.test_registration_id AND t.running_number IN (3, 6)
            ) AND score IS NOT NULL
            """;

        try {
            int updated = jdbcTemplate.update(convertDivisor60);
            log.info("Converted {} scores using divisor 60", updated);
        } catch (Exception e) {
            log.error("Error converting with divisor 60: {}", e.getMessage());
        }

        try {
            int updated = jdbcTemplate.update(convertDivisor30);
            log.info("Converted {} scores using divisor 30", updated);
        } catch (Exception e) {
            log.error("Error converting with divisor 30: {}", e.getMessage());
        }
    }

    private void copyAndConvertFromPoints() {
        // Tests with running_number 1,2,4,5 use divisor 60
        String convertDivisor60 = """
            UPDATE test_results tr
            SET score = CAST(points AS REAL) / 60.0 * 100.0
            WHERE EXISTS (
                SELECT 1 FROM test_registrations reg
                JOIN tests t ON reg.test_id = t.id
                WHERE reg.id = tr.test_registration_id AND t.running_number IN (1, 2, 4, 5)
            ) AND points IS NOT NULL AND score IS NULL
            """;

        // Tests with running_number 3,6 use divisor 30  
        String convertDivisor30 = """
            UPDATE test_results tr
            SET score = CAST(points AS REAL) / 30.0 * 100.0
            WHERE EXISTS (
                SELECT 1 FROM test_registrations reg
                JOIN tests t ON reg.test_id = t.id
                WHERE reg.id = tr.test_registration_id AND t.running_number IN (3, 6)
            ) AND points IS NOT NULL AND score IS NULL
            """;

        try {
            int updated = jdbcTemplate.update(convertDivisor60);
            log.info("Copied and converted {} scores using divisor 60", updated);
        } catch (Exception e) {
            log.error("Error copying/converting with divisor 60: {}", e.getMessage());
        }

        try {
            int updated = jdbcTemplate.update(convertDivisor30);
            log.info("Copied and converted {} scores using divisor 30", updated);
        } catch (Exception e) {
            log.error("Error copying/converting with divisor 30: {}", e.getMessage());
        }

        // Optionally drop the points column after successful migration
        try {
            jdbcTemplate.execute("ALTER TABLE test_results DROP COLUMN points");
            log.info("Dropped old 'points' column");
        } catch (Exception e) {
            log.debug("Could not drop points column: {}", e.getMessage());
        }
    }
}
