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
     * Count all failed sittings (attended AND graded as fail) for a user across all tests in a course.
     * Each failed attempt counts separately - so failing the same test twice = 2 failures.
     */
    @Query("SELECT COUNT(tr) FROM TestResult tr " +
           "JOIN tr.testRegistration trreg " +
           "WHERE trreg.user = :user AND trreg.test.course.id = :courseId " +
           "AND tr.attended = true AND tr.passed = false")
    long countFailedSittingsByUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Count failed sittings of a specific test for a user.
     */
    @Query("SELECT COUNT(tr) FROM TestResult tr " +
           "JOIN tr.testRegistration trreg " +
           "WHERE trreg.user = :user AND trreg.test.id = :testId " +
           "AND tr.attended = true AND tr.passed = false")
    long countFailedSittingsByUserAndTest(@Param("user") User user, @Param("testId") Long testId);

    /**
     * Find the most recent attended test for a user in a course.
     * Returns the scheduledAt date of the most recent test date where the user attended.
     */
    @Query("SELECT MAX(trreg.testDate.scheduledAt) FROM TestResult tr " +
           "JOIN tr.testRegistration trreg " +
           "WHERE trreg.user = :user AND trreg.test.course.id = :courseId " +
           "AND tr.attended = true")
    java.time.LocalDateTime findMostRecentAttendedTestDate(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Check if a user has any test registration scheduled in the future for a course.
     */
    @Query("SELECT COUNT(trreg) > 0 FROM TestRegistration trreg " +
           "WHERE trreg.user = :user AND trreg.test.course.id = :courseId " +
           "AND trreg.testDate.scheduledAt > :now")
    boolean hasFutureRegistration(@Param("user") User user, @Param("courseId") Long courseId, @Param("now") java.time.LocalDateTime now);

    /**
     * Find the ID of a test that a user has passed.
     */
    @Query("SELECT trreg.test.id FROM TestResult tr " +
           "JOIN tr.testRegistration trreg " +
           "WHERE trreg.user = :user AND trreg.test.course.id = :courseId " +
           "AND tr.passed = true")
    Set<Long> findPassedTestIdsByUserAndCourseIncludingDemo(@Param("user") User user, @Param("courseId") Long courseId);
}
