package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /**
     * Native query for migration: returns (test_result_id, points, running_number) for results
     * that still have legacy points data but no percent_score yet.
     */
    @Query(value = """
        SELECT tr.id AS result_id, tr.points, t.running_number
        FROM test_results tr
        INNER JOIN test_registrations tre ON tr.test_registration_id = tre.id
        INNER JOIN tests t ON tre.test_id = t.id
        WHERE tr.points IS NOT NULL AND (tr.percent_score IS NULL OR tr.points != tr.percent_score)
        """,
           nativeQuery = true)
    List<Object[]> findResultsNeedMigration();

    @Modifying
    @Query(value = "UPDATE test_results SET percent_score = :percentScore WHERE id = :resultId",
           nativeQuery = true)
    void updatePercentScore(@Param("resultId") Long resultId, @Param("percentScore") Double percentScore);
}
