package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /** Count of failed test results for a user within the given course run. */
    @Query("SELECT COUNT(tr) FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "WHERE reg.user = :user AND reg.testDate.courseRun.id = :runId AND tr.passed = false")
    long countFailedByUserAndRunId(@Param("user") User user, @Param("runId") Long runId);

    /** Find all failed test registrations for a user within the given course run. */
    @Query("SELECT tr FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "WHERE reg.user = :user AND reg.testDate.courseRun.id = :runId AND tr.passed = false")
    List<TestResult> findFailedByUserAndRunId(@Param("user") User user, @Param("runId") Long runId);
}
