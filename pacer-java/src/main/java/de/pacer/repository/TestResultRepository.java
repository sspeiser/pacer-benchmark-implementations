package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.LocalDate;
import java.util.Optional;
import java.util.Set;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /**
     * Returns the set of distinct test running numbers that a user has passed across all
     * their course runs. Only considers results where passed = true and only includes
     * test registrations whose TestDate belongs to the same course (courseId).
     */
    @Query("SELECT DISTINCT reg.test.runningNumber FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "JOIN reg.testDate td " +
           "WHERE reg.user = :user AND td.courseRun.course.id = :courseId AND tr.passed = true")
    Set<Integer> findPassedTestNumbersByUser(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Returns the set of distinct test running numbers that a user has failed across all
     * their course runs. Only considers results where attended = true AND passed = false.
     * A test is counted as failed only when the student actually attended and was graded fail.
     */
    @Query("SELECT DISTINCT reg.test.runningNumber FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "JOIN reg.testDate td " +
           "WHERE reg.user = :user AND td.courseRun.course.id = :courseId AND tr.attended = true AND tr.passed = false")
    Set<Integer> findFailedTestNumbersByUser(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Returns the total count of failed sittings for a user across all tests and runs of a course.
     * A failed sitting is a test result where attended = true AND passed = false.
     * Failing the same test multiple times counts each time.
     */
    @Query("SELECT COUNT(tr) FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "JOIN reg.testDate td " +
           "WHERE reg.user = :user AND td.courseRun.course.id = :courseId AND tr.attended = true AND tr.passed = false")
    long countFailedSittingsByUser(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Returns the count of failed sittings for a specific test running number.
     * A failed sitting is a test result where attended = true AND passed = false.
     */
    @Query("SELECT COUNT(tr) FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "JOIN reg.testDate td " +
           "WHERE reg.user = :user AND td.courseRun.course.id = :courseId " +
           "AND reg.test.runningNumber = :runningNumber AND tr.attended = true AND tr.passed = false")
    long countFailedSittingsByUserAndTestNumber(@Param("user") User user, @Param("courseId") Long courseId, @Param("runningNumber") Integer runningNumber);

    /**
     * Returns the date (local date) of the most recent test a user attended.
     * Only considers tests where the user was present (attended = true).
     * Returns null if the user has never attended a test.
     */
    @Query(value = "SELECT DATE(MAX(td.scheduled_at)) FROM test_results tr " +
           "JOIN test_registrations reg ON reg.id = tr.test_registration_id " +
           "JOIN test_dates td ON td.id = reg.test_date_id " +
           "JOIN course_runs cr ON cr.id = td.course_run_id " +
           "WHERE reg.user_id = :userId AND cr.course_id = :courseId AND tr.attended = 1",
           nativeQuery = true)
    LocalDate findLastAttendedDateByUserId(@Param("courseId") Long courseId, @Param("userId") Long userId);

    /**
     * Returns the minimum running number of a test in the course that the user has NOT passed.
     * This is used to determine the next test a student should be registered for.
     * Returns null if the user has passed every test in the course.
     */
    @Query(value = "SELECT MIN(t.running_number) FROM tests t " +
           "WHERE t.course_id = :courseId AND t.running_number NOT IN (" +
           "  SELECT t2.running_number FROM tests t2 " +
           "  JOIN test_registrations tr ON tr.test_id = t2.id " +
           "  JOIN test_results res ON res.test_registration_id = tr.id " +
           "  JOIN test_dates td ON td.id = tr.test_date_id " +
           "  JOIN course_runs cr ON cr.id = td.course_run_id " +
           "  WHERE tr.user_id = :userId AND cr.course_id = :courseId AND res.passed = true)"
           , nativeQuery = true)
    Integer findNextUnpassedTestNumberByUserId(@Param("courseId") Long courseId, @Param("userId") Long userId);
}
