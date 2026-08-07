package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;
import java.util.Set;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /**
     * Find all test IDs for which the given user has a passing result (attended AND passed).
     */
    @Query("SELECT DISTINCT tr.test.id FROM TestResult r " +
           "JOIN r.testRegistration tr " +
           "WHERE tr.user = :user AND r.attended = true AND r.passed = true")
    Set<Long> findPassedTestIdsByUser(@Param("user") User user);

    /**
     * Find test results where percentage IS NULL (no score recorded).
     */
    @Query("SELECT r FROM TestResult r WHERE r.percentage IS NULL ORDER BY r.id")
    List<TestResult> findByPercentageIsNull();
}
