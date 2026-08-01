package de.pacer.service;

import de.pacer.domain.TestResult;
import de.pacer.repository.TestResultRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import jakarta.annotation.PostConstruct;
import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * One-time migration: converts old points values to percentage scores (0-100).
 * Safe to run multiple times — only processes rows where score is NULL and
 * points is non-null. Skips gracefully if the old 'points' column does not exist
 * (fresh database with new schema).
 */
@Component
public class ScoreMigrationRunner {

    private static final Logger log = LoggerFactory.getLogger(ScoreMigrationRunner.class);

    // Test number → divisor mapping. Tests 1,2,4,5 were graded out of 60; tests 3,6 out of 30.
    private static final Map<Integer, Double> DIVISORS = Map.of(
            1, 60.0, 2, 60.0, 3, 30.0, 4, 60.0, 5, 60.0, 6, 30.0
    );

    private final TestResultRepository testResultRepository;
    private final javax.sql.DataSource dataSource;

    public ScoreMigrationRunner(TestResultRepository testResultRepository,
                                javax.sql.DataSource dataSource) {
        this.testResultRepository = testResultRepository;
        this.dataSource = dataSource;
    }

    @PostConstruct
    @Transactional
    public void migrate() {
        // Check if the old 'points' column exists — on a fresh database it won't.
        if (!hasPointsColumn()) {
            log.info("No 'points' column found — database uses new schema. Migration skipped.");
            return;
        }

        try {
            List<Object[]> rows = testResultRepository.findUnmigratedResults();
            if (rows.isEmpty()) {
                log.info("No unmigrated test results found.");
                return;
            }

            List<TestResult> toSave = new ArrayList<>();
            for (Object[] row : rows) {
                Long resultId = ((Number) row[0]).longValue();
                Integer points = row[1] != null ? ((Number) row[1]).intValue() : null;
                int runningNumber = ((Number) row[2]).intValue();

                if (points == null) {
                    // No score recorded — nothing to convert
                    continue;
                }

                Double divisor = DIVISORS.get(runningNumber);
                if (divisor == null) {
                    log.warn("Result {} on test #{} has no known scale (test number outside 1-6) — skipping conversion for manual review.",
                            resultId, runningNumber);
                    continue;
                }

                double percentage = points / divisor * 100.0;

                testResultRepository.findById(resultId).ifPresent(result -> {
                    result.setScore(percentage);
                    toSave.add(result);
                    if (percentage < 0 || percentage > 100) {
                        log.warn("Result {} converts to {}% (outside 0-100 range) from {} points on test #{} — data quality issue.",
                                resultId, percentage, points, runningNumber);
                    }
                });
            }

            if (!toSave.isEmpty()) {
                testResultRepository.saveAll(toSave);
            }
            log.info("Migrated {} test results from points to percentage.", toSave.size());
        } catch (Exception e) {
            log.warn("Migration failed — database may not contain old data: {}", e.getMessage());
        }
    }

    private boolean hasPointsColumn() {
        try (Connection conn = dataSource.getConnection()) {
            DatabaseMetaData meta = conn.getMetaData();
            try (ResultSet columns = meta.getColumns(null, null, "test_results", null)) {
                while (columns.next()) {
                    String colName = columns.getString("COLUMN_NAME");
                    if ("points".equals(colName)) {
                        return true;
                    }
                }
            }
        } catch (SQLException e) {
            log.warn("Could not check for 'points' column: {}", e.getMessage());
        }
        return false;
    }
}
