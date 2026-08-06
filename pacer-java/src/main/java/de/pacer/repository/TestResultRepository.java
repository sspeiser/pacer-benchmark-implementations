package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.LocalDateTime;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /** Count total failed sittings for a user in a course (attended AND passed=false).
     * Excludes demo-run registrations. */
    @Query("SELECT COUNT(tr) FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "JOIN reg.testDate td " +
           "WHERE reg.user = :user AND reg.test.course.id = :courseId " +
           "AND tr.attended = true AND tr.passed = false " +
           "AND (td.courseRun.status IS NULL OR NOT td.courseRun.status = 'demo')")
    long countFailedSittingsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Count failed sittings of a specific test for a user (attended AND passed=false).
     * Excludes demo-run registrations. */
    @Query("SELECT COUNT(tr) FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "JOIN reg.testDate td " +
           "WHERE reg.user = :user AND reg.test.id = :testId " +
           "AND tr.attended = true AND tr.passed = false " +
           "AND (td.courseRun.status IS NULL OR NOT td.courseRun.status = 'demo')")
    long countFailedSittingsByUserAndTestId(@Param("user") User user, @Param("testId") Long testId);

    /** Find the most recent test date's scheduled time that a user attended.
     * Excludes demo-run registrations. */
    @Query("SELECT MAX(td.scheduledAt) FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "JOIN reg.testDate td " +
           "WHERE reg.user = :user AND reg.test.course.id = :courseId " +
           "AND tr.attended = true " +
           "AND (td.courseRun.status IS NULL OR NOT td.courseRun.status = 'demo')")
    LocalDateTime findMaxAttendedScheduledAtByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Check if a user has any test registration for a future date in a course.
     * Excludes demo-run registrations. */
    @Query("SELECT COUNT(tr) > 0 FROM TestRegistration tr " +
           "JOIN tr.testDate td " +
           "WHERE tr.user = :user AND tr.test.course.id = :courseId " +
           "AND td.scheduledAt > :now " +
           "AND (td.courseRun.status IS NULL OR NOT td.courseRun.status = 'demo')")
    boolean hasFutureRegistrationByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId, @Param("now") LocalDateTime now);
}
