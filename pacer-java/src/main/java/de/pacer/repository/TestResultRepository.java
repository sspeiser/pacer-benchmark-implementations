package de.pacer.repository;

import de.pacer.domain.TestResult;
import de.pacer.domain.TestRegistration;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;

import java.util.List;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /**
     * Fetch all test results with their registration and associated test (for migration).
     */
    @Query("SELECT tr FROM TestResult tr JOIN FETCH tr.testRegistration reg " +
           "JOIN FETCH reg.test t ORDER BY t.runningNumber")
    List<TestResult> findAllWithTestAndRegistration();

    /**
     * Check if any row still has NULL in percentage but non-NULL points (migration needed).
     */
    @Query("SELECT COUNT(tr) FROM TestResult tr WHERE tr.percentage IS NULL AND tr.points IS NOT NULL")
    long countUnmigratedWithPoints();

    /**
     * Fetch rows that need migration: have points but no percentage.
     */
    @Query("SELECT tr FROM TestResult tr JOIN FETCH tr.testRegistration reg " +
           "JOIN FETCH reg.test t WHERE tr.percentage IS NULL AND tr.points IS NOT NULL ORDER BY t.runningNumber")
    List<TestResult> findUnmigratedWithPoints();
}
