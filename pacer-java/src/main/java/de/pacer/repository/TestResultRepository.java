package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {

    @Query("SELECT tr FROM TestResult tr JOIN FETCH tr.testRegistration WHERE tr.testRegistration = :testRegistration")
    Optional<TestResult> findByTestRegistration(@Param("testRegistration") TestRegistration testRegistration);

    /**
     * Find all test results for a user's registrations on a specific test across all runs.
     */
    @Query("SELECT tr FROM de.pacer.domain.TestResult tr " +
           "JOIN FETCH tr.testRegistration reg " +
           "WHERE reg.user = :user AND reg.test = :test")
    List<TestResult> findByUserAndTest(@Param("user") de.pacer.domain.User user, @Param("test") de.pacer.domain.Test test);

    /**
     * Find all test results for a user across all tests in a course.
     */
    @Query("SELECT tr FROM de.pacer.domain.TestResult tr " +
           "JOIN FETCH tr.testRegistration reg " +
           "JOIN FETCH reg.test t " +
           "WHERE reg.user = :user AND t.course.id = :courseId")
    List<TestResult> findByUserAndCourse(@Param("user") de.pacer.domain.User user, @Param("courseId") Long courseId);

    /**
     * Find the test IDs for which a user has a passing result in the given course.
     * A passing result means attended=true and passed=true.
     */
    @Query("SELECT DISTINCT reg.test.id FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "WHERE reg.user = :user AND tr.attended = true AND tr.passed = true AND reg.test.course.id = :courseId")
    List<Long> findPassedTestIdsByUserAndCourse(@Param("user") de.pacer.domain.User user, @Param("courseId") Long courseId);

    /**
     * Count the total number of failed sittings (attended and graded as failing) for a user
     * across all tests in the course and all runs. Multiple failures of the same test count separately.
     */
    @Query("SELECT COUNT(tr) FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "WHERE reg.user = :user AND tr.attended = true AND tr.passed = false AND reg.test.course.id = :courseId")
    long countFailedSittingsForUserAndCourse(@Param("user") de.pacer.domain.User user, @Param("courseId") Long courseId);

    /**
     * Count failed sittings for a specific test by a user across all runs.
     */
    @Query("SELECT COUNT(tr) FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "WHERE reg.user = :user AND reg.test.id = :testId AND tr.attended = true AND tr.passed = false")
    long countFailedSittingsForUserAndTest(@Param("user") de.pacer.domain.User user, @Param("testId") Long testId);

    /**
     * Find the most recent scheduledAt of an attended test for a user across all runs.
     */
    @Query("SELECT MAX(reg.testDate.scheduledAt) FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "WHERE reg.user = :user AND tr.attended = true")
    LocalDateTime findLatestAttendedTestDateForUser(@Param("user") de.pacer.domain.User user);

    /**
     * Check if a user has any test registration with a scheduled date in the future.
     */
    @Query("SELECT COUNT(tr) > 0 FROM TestRegistration tr " +
           "WHERE tr.user = :user AND tr.testDate.scheduledAt > :now")
    boolean hasFutureRegistration(@Param("user") de.pacer.domain.User user, @Param("now") java.time.LocalDateTime now);
}
