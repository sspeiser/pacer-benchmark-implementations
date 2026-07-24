package de.pacer.config;

import de.pacer.domain.TestResult;
import de.pacer.repository.TestResultRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Map;

/**
 * One-time, idempotent conversion of legacy per-test point scores into 0-100
 * percentages. Runs on every startup; a result is only picked up while its
 * `percentage` is still null and its legacy `points` value is present, so
 * already-migrated (or never-scored) rows are left alone on later runs.
 */
@Component
public class TestResultPercentageMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(TestResultPercentageMigration.class);

    // Historical point scale per test sequence number (test's position within its course).
    private static final Map<Integer, Integer> SCALE_BY_TEST_NUMBER = Map.of(
            1, 60,
            2, 60,
            3, 30,
            4, 60,
            5, 60,
            6, 30
    );

    private final TestResultRepository testResultRepository;

    public TestResultPercentageMigration(TestResultRepository testResultRepository) {
        this.testResultRepository = testResultRepository;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        List<TestResult> pending = testResultRepository.findLegacyResultsPendingPercentageMigration();
        for (TestResult result : pending) {
            int testNumber = result.getTestRegistration().getTest().getRunningNumber();
            Integer divisor = SCALE_BY_TEST_NUMBER.get(testNumber);
            if (divisor == null) {
                log.warn("Test result id={} has legacy points={} for test number={}, which has no known " +
                                "point scale. Leaving unconverted; needs manual review.",
                        result.getId(), result.getPoints(), testNumber);
                continue;
            }

            double pct = result.getPoints() / (double) divisor * 100.0;
            if (pct < 0 || pct > 100) {
                log.warn("Test result id={} converted to out-of-range percentage={} (points={}, divisor={} " +
                                "for test number={}). Storing as-is; this is a data-quality issue to review.",
                        result.getId(), pct, result.getPoints(), divisor, testNumber);
            }
            result.setPercentage(pct);
        }
    }
}
