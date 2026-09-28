package de.pacer.repository;

import de.pacer.domain.Test;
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
     * Find all tests that a user has passed for a given course.
     * A "passed" result means attended=true and passed=true.
     */
    @Query("SELECT trreg.test.id FROM TestResult tr " +
           "JOIN tr.testRegistration trreg " +
           "WHERE trreg.user = :user AND trreg.test.course.id = :courseId " +
           "AND tr.attended = true AND tr.passed = true")
    Set<Long> findPassedTestIdsByUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    /** Same as above but for a specific course run (excluding demo runs). */
    @Query("SELECT trreg.test.id FROM TestResult tr " +
           "JOIN tr.testRegistration trreg " +
           "JOIN trreg.testDate td " +
           "JOIN td.courseRun cr " +
           "WHERE trreg.user = :user AND cr.course.id = :courseId " +
           "AND tr.attended = true AND tr.passed = true " +
           "AND cr.status != 'demo'")
    Set<Long> findPassedTestIdsByUserAndCourseExcludingDemo(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Count total failed sittings (attended AND passing=false) for a user across
     * all tests and runs of a course, excluding demo runs.
     */
    @Query("SELECT COUNT(tr) FROM TestResult tr " +
           "JOIN tr.testRegistration trreg " +
           "JOIN trreg.testDate td " +
           "JOIN td.courseRun cr " +
           "WHERE trreg.user = :user AND cr.course.id = :courseId " +
           "AND tr.attended = true AND tr.passed = false " +
           "AND cr.status != 'demo'")
    long countTotalFailedSittingsByUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Count failed sittings of a specific test for a user, excluding demo runs.
     */
    @Query("SELECT COUNT(tr) FROM TestResult tr " +
           "JOIN tr.testRegistration trreg " +
           "JOIN trreg.testDate td " +
           "JOIN td.courseRun cr " +
           "WHERE trreg.user = :user AND trreg.test.id = :testId " +
           "AND tr.attended = true AND tr.passed = false " +
           "AND cr.status != 'demo'")
    long countFailedSittingsByUserAndTest(@Param("user") User user, @Param("testId") Long testId);

    /**
     * Find the most recent attended test registration for a user in a course,
     * excluding demo runs. Returns the scheduled_at of the test date.
     */
    @Query("SELECT td.scheduledAt FROM TestResult tr " +
           "JOIN tr.testRegistration trreg " +
           "JOIN trreg.testDate td " +
           "JOIN td.courseRun cr " +
           "WHERE trreg.user = :user AND cr.course.id = :courseId " +
           "AND tr.attended = true " +
           "AND cr.status != 'demo' " +
           "ORDER BY td.scheduledAt DESC")
    List<java.time.LocalDateTime> findMostRecentAttendedTestDatesByUser(@Param("user") User user, @Param("courseId") Long courseId);
}
