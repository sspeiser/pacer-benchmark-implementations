package de.pacer.repository;

import de.pacer.domain.Test;
import de.pacer.domain.TestDate;
import de.pacer.domain.TestRegistration;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface TestRegistrationRepository extends JpaRepository<TestRegistration, Long> {
    Optional<TestRegistration> findByUserAndTestAndTestDate(User user, Test test, TestDate testDate);

    Optional<TestRegistration> findByUserAndTest(User user, Test test);

    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.testDate WHERE tr.user = :user AND tr.test.course.id = :courseId")
    List<TestRegistration> findByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    @Query("SELECT tr FROM TestRegistration tr WHERE tr.testDate.courseRun.id = :courseRunId AND tr.user = :user")
    List<TestRegistration> findByUserAndCourseRunId(@Param("user") User user, @Param("courseRunId") Long courseRunId);

    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.test WHERE tr.testDate = :testDate ORDER BY tr.user.lastName, tr.user.firstName")
    List<TestRegistration> findByTestDateWithDetails(@Param("testDate") TestDate testDate);

    boolean existsByTestDateCourseRunIdAndUser(Long courseRunId, User user);

    // Eagerly loads user/testDate so callers can check reg.getUser()/reg.getTestDate()
    // without open-in-view; both are otherwise LAZY and their session closes with findById.
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.testDate WHERE tr.id = :id")
    Optional<TestRegistration> findWithTestDateById(@Param("id") Long id);

    /**
     * Count distinct tests a user is registered for across all runs in a course.
     */
    @Query("SELECT COUNT(DISTINCT tr.test.id) FROM TestRegistration tr WHERE tr.user = :user AND tr.test.course.id = :courseId")
    long countDistinctTestsRegisteredForUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Find all registrations for a specific test by a user across all runs.
     */
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.test WHERE tr.user = :user AND tr.test.id = :testId ORDER BY tr.testDate.scheduledAt")
    List<TestRegistration> findByUserAndTestId(@Param("user") User user, @Param("testId") Long testId);

    /**
     * Check if a registration already exists for a user, test, and test date.
     */
    boolean existsByUserAndTestAndTestDate(User user, Test test, TestDate testDate);

    /**
     * Check if a registration already exists for a user and test on any of the given test dates' course run.
     */
    @Query("SELECT tr FROM TestRegistration tr " +
           "WHERE tr.user = :user AND tr.test.id = :testId AND tr.testDate.id = :testDateId")
    Optional<TestRegistration> findByUserAndTestIdAndTestDateId(@Param("user") User user, @Param("testId") Long testId, @Param("testDateId") Long testDateId);

    /**
     * Check if a user has any registration for a future test date (scheduledAt after the given time).
     */
    @Query("SELECT COUNT(tr) > 0 FROM TestRegistration tr " +
           "WHERE tr.user = :user AND tr.testDate.scheduledAt > :afterTime")
    boolean hasFutureRegistration(@Param("user") User user, @Param("afterTime") java.time.LocalDateTime afterTime);

    /**
     * Find all registrations for a user in a course with their test date's scheduled time.
     */
    @Query("SELECT tr FROM TestRegistration tr " +
           "JOIN FETCH tr.testDate td " +
           "WHERE tr.user = :user AND tr.test.course.id = :courseId")
    List<TestRegistration> findWithTestDateForUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);
}
