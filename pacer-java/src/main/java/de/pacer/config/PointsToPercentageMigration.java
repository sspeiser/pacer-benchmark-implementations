package de.pacer.config;

import de.pacer.domain.TestResult;
import de.pacer.repository.TestResultRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

/**
 * One-time historical migration: converts the old unscaled "points" scores in
 * test_results to a 0-100 percentage.
 *
 * <p>Tests were graded on per-test scales: tests 1, 2, 4 and 5 out of 60 points,
 * tests 3 and 6 out of 30. The test number is the test's running number within
 * its course, reached via result → registration → test.
 *
 * <p>Rules:
 * <ul>
 *   <li>null scores stay null — nothing is invented;</li>
 *   <li>a test number outside 1-6 has no known scale: left unconverted and
 *       reported for manual review;</li>
 *   <li>a conversion outside 0-100 is stored as computed (never clamped) and
 *       reported — it signals bad source data.</li>
 * </ul>
 *
 * <p>Idempotent: a row in pacer_migration_flags records that the migration ran,
 * and the update itself only touches rows that still have no percentage.
 */
@Component
public class PointsToPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(PointsToPercentageMigration.class);
    private static final String FLAG_NAME = "points_to_percentage";

    private final JdbcTemplate jdbc;
    private final TestResultRepository testResultRepository;

    public PointsToPercentageMigration(JdbcTemplate jdbc,
                                       TestResultRepository testResultRepository) {
        this.jdbc = jdbc;
        this.testResultRepository = testResultRepository;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        jdbc.execute("CREATE TABLE IF NOT EXISTS pacer_migration_flags (name TEXT PRIMARY KEY, applied_at TEXT)");
        Integer alreadyApplied = jdbc.queryForObject(
                "SELECT COUNT(*) FROM pacer_migration_flags WHERE name = ?",
                Integer.class, FLAG_NAME);
        if (alreadyApplied != null && alreadyApplied > 0) {
            log.info("Score migration '{}' already applied, skipping.", FLAG_NAME);
            return;
        }

        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT r.id AS result_id, r.points AS points, t.running_number AS running_number, " +
                "t.title AS test_title, u.username AS username " +
                "FROM test_results r " +
                "JOIN test_registrations reg ON reg.id = r.test_registration_id " +
                "JOIN tests t ON t.id = reg.test_id " +
                "LEFT JOIN users u ON u.id = reg.user_id " +
                "WHERE r.points IS NOT NULL AND r.percentage IS NULL");

        int converted = 0;
        for (Map<String, Object> row : rows) {
            long resultId = ((Number) row.get("result_id")).longValue();
            double points = ((Number) row.get("points")).doubleValue();
            int runningNumber = ((Number) row.get("running_number")).intValue();
            Object testTitle = row.get("test_title");
            Object username = row.get("username");

            Integer divisor = divisorFor(runningNumber);
            if (divisor == null) {
                log.warn("test_results.id={} (test #{} '{}', user '{}') has {} points, but test number {} has no known scale; left unconverted — needs manual review",
                        resultId, runningNumber, testTitle, username, points, runningNumber);
                continue;
            }

            double percentage = points * 100.0 / divisor;
            if (percentage < 0 || percentage > 100) {
                log.warn("test_results.id={} (test #{} '{}', user '{}') converts to {}%, which is outside 0-100; stored unclamped — needs manual review",
                        resultId, runningNumber, testTitle, username, percentage);
            }

            TestResult result = testResultRepository.findById(resultId).orElse(null);
            if (result == null) {
                continue;
            }
            result.setPercentage(percentage);
            testResultRepository.save(result);
            converted++;
        }

        jdbc.update("INSERT INTO pacer_migration_flags (name, applied_at) VALUES (?, ?)",
                FLAG_NAME, LocalDateTime.now().toString());
        log.info("Applied one-time score migration '{}' (points -> percentage) on {} row(s).",
                FLAG_NAME, converted);
    }

    private static Integer divisorFor(int runningNumber) {
        return switch (runningNumber) {
            case 1, 2, 4, 5 -> 60;
            case 3, 6 -> 30;
            default -> null;
        };
    }
}
