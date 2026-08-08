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

import java.util.List;
import java.util.Map;

/**
 * One-time historical migration: test results used to be stored as raw points
 * on a per-test scale (tests 1, 2, 4, 5 out of 60; tests 3 and 6 out of 30).
 * Every pre-existing result is converted to a 0-100 percentage by dividing by
 * its test's scale and multiplying by 100.
 *
 * <p>Runs automatically on application startup. It is safe against a database
 * that already holds results in the old shape (that is the normal case) and is
 * idempotent: a marker row in {@code app_meta} records that the conversion has
 * been applied, so it never runs twice against the same database.
 *
 * <p>Results with no score stay null. Results whose test number has no known
 * scale (outside 1-6) are left unconverted and logged for manual review.
 * Results that convert to a value outside 0-100 indicate a data-quality
 * problem: they are stored as-is (never clamped) and logged for review.
 */
@Component
public class TestScoreMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestScoreMigration.class);

    private static final String MARKER_KEY = "test_score_to_percentage_v1";
    private static final String MARKER_VALUE = "done";

    /** Scale (points divisor) per test number within a course. */
    private static final Map<Integer, Double> SCALES = Map.of(
            1, 60.0,
            2, 60.0,
            3, 30.0,
            4, 60.0,
            5, 60.0,
            6, 30.0
    );

    private final JdbcTemplate jdbcTemplate;
    private final TestResultRepository testResultRepository;

    public TestScoreMigration(JdbcTemplate jdbcTemplate, TestResultRepository testResultRepository) {
        this.jdbcTemplate = jdbcTemplate;
        this.testResultRepository = testResultRepository;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        jdbcTemplate.execute("CREATE TABLE IF NOT EXISTS app_meta (meta_key TEXT PRIMARY KEY, meta_value TEXT)");

        Integer done = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM app_meta WHERE meta_key = ? AND meta_value = ?",
                Integer.class, MARKER_KEY, MARKER_VALUE);
        if (done != null && done > 0) {
            log.info("Test score -> percentage migration already applied; skipping.");
            return;
        }

        List<TestResult> results = testResultRepository.findAll();
        int converted = 0;
        int warnings = 0;
        for (TestResult result : results) {
            if (result.getPoints() == null) {
                continue; // not yet graded -> stays null
            }
            double raw = result.getPoints();
            int testNumber = result.getTestRegistration().getTest().getRunningNumber();
            Double scale = SCALES.get(testNumber);
            if (scale == null) {
                warnings++;
                log.warn("Test score migration: result id={} (registration id={}, test '{}' running number {}) has no known scale; left unconverted for manual review.",
                        result.getId(), result.getTestRegistration().getId(),
                        result.getTestRegistration().getTest().getTitle(), testNumber);
                continue;
            }
            double percentage = round4(raw / scale * 100.0);
            result.setPoints(percentage);
            testResultRepository.save(result);
            converted++;
            if (percentage < 0.0 || percentage > 100.0) {
                warnings++;
                log.warn("Test score migration: result id={} (test '{}' running number {}) converted {} points to {}%, which is outside 0-100; stored as-is for manual review (not clamped).",
                        result.getId(), result.getTestRegistration().getTest().getTitle(), testNumber, raw, percentage);
            }
        }

        jdbcTemplate.update("INSERT INTO app_meta (meta_key, meta_value) VALUES (?, ?)", MARKER_KEY, MARKER_VALUE);
        log.info("Test score -> percentage migration applied: converted {} result(s), {} warning(s) logged.", converted, warnings);
    }

    /** Rounds to 4 decimal places to eliminate floating-point noise while keeping exact formulas exact. */
    private double round4(double value) {
        return Math.round(value * 10000.0) / 10000.0;
    }
}
