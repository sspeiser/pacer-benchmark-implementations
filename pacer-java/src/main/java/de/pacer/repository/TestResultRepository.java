package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.LocalDateTime;
import java.util.Optional;
import java.util.Set;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /** Return the distinct test-ids for which a user has a passing result (attended + passed). */
    @Query("SELECT DISTINCT reg.test.id FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "WHERE reg.user = :user AND tr.attended = true AND tr.passed = true")
    Set<Long> findPassedTestIdsByUser(@Param("user") User user);

    /**
     * Count the total number of failed sittings for a user on a specific test (by running number).
     * A "failed sitting" is a registration where attended=true and passed=false, excluding Demo runs.
     */
    @Query("SELECT COUNT(tr) FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "JOIN reg.testDate td " +
           "JOIN td.courseRun cr " +
           "WHERE reg.user = :user " +
           "AND reg.test.runningNumber = :runningNumber " +
           "AND tr.attended = true " +
           "AND tr.passed = false " +
           "AND LOWER(cr.status) <> 'demo'")
    long countFailedSittingsByUserAndRunningNumber(@Param("user") User user, @Param("runningNumber") int runningNumber);

    /**
     * Count the total number of failed sittings across ALL tests for a user, excluding Demo runs.
     */
    @Query("SELECT COUNT(tr) FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "JOIN reg.testDate td " +
           "JOIN td.courseRun cr " +
           "WHERE reg.user = :user " +
           "AND reg.test.course.id = :courseId " +
           "AND tr.attended = true " +
           "AND tr.passed = false " +
           "AND LOWER(cr.status) <> 'demo'")
    long countTotalFailedSittingsByUser(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Find the most recent test date at which a user attended a test (excluding Demo runs).
     */
    @Query("SELECT MAX(td.scheduledAt) FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "JOIN reg.testDate td " +
           "JOIN td.courseRun cr " +
           "WHERE reg.user = :user " +
           "AND reg.test.course.id = :courseId " +
           "AND tr.attended = true " +
           "AND LOWER(cr.status) <> 'demo'")
    Optional<LocalDateTime> findMostRecentAttendedTestDate(@Param("user") User user, @Param("courseId") Long courseId);
}
