package de.pacer.service;

import de.pacer.domain.*;
import de.pacer.repository.*;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.util.List;
import java.util.Map;

@Service
public class MigrationService implements ApplicationRunner {
    private static final Logger log = LoggerFactory.getLogger(MigrationService.class);
    private final JdbcTemplate jdbcTemplate;
    private final TestRegistrationRepository testRegistrationRepository;

    public MigrationService(JdbcTemplate jdbcTemplate, 
                            TestRegistrationRepository testRegistrationRepository) {
        this.jdbcTemplate = jdbcTemplate;
        this.testRegistrationRepository = testRegistrationRepository;
    }

    @Override
    public void run(org.springframework.boot.ApplicationArguments args) {
        migrate();
    }

    private void migrate() {
        log.info("Performing points -> percentage migration...");
        ensureScoreColumnExists();
        
        try {
            List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT id, test_registration_id, points FROM test_results WHERE points IS NOT NULL AND (score IS NULL OR score < 0)"
            );

            for (Map<String, Object> row : rows) {
                Long resultId = (Long) row.get("id");
                Long regId = (Long) row.get("test_registration_id");
                Integer points = (Integer) row.get("points");

                Double score = null;
                var reg = testRegistrationRepository.findById(regId);
                if (reg.isPresent()) {
                    Test test = reg.get().getTest();
                    int seq = test.getRunningNumber();
                    
                    if (seq >= 1 && seq <= 6) {
                        double divisor = (seq == 3 || seq == 6) ? 30.0 : 60.0;
                        score = (points * 100.0) / divisor;
                        if (score < 0 || score > 100) {
                            log.warn("Migration warning: Result ID {} converted to out-of-range percentage {}% (points={}, seq={})", 
                                resultId, score, points, seq);
                        }
                    } else {
                        log.warn("Migration warning: Result ID {} belongs to test with unknown sequence number {} (outside 1-6)", 
                            resultId, seq);
                        // Mark as "processed but unconverted" using a sentinel to stop repeated logs if you wish,
                        // but let's stick to the spec. If we want to avoid repeat logs, we need a flag.
                        // Let's use -1.0 as "unconverted".
                        score = -1.0; 
                    }
                }

                if (score != null) {
                    jdbcTemplate.update("UPDATE test_results SET score = ? WHERE id = ?", score, resultId);
                }
            }
        } catch (Exception e) {
            log.error("Migration failed", e);
        }
    }

    private void ensureScoreColumnExists() {
        try {
            jdbcTemplate.execute("ALTER TABLE test_results ADD COLUMN score REAL");
        } catch (Exception ignored) {}
    }
}
