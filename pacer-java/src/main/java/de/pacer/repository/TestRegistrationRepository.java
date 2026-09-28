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

    /** Test registrations for a user and course, excluding those from Demo runs. */
    @Query("SELECT tr FROM TestRegistration tr " +
           "JOIN FETCH tr.test" +
           " WHERE tr.user = :user AND tr.test.course.id = :courseId " +
           "AND tr.testDate.courseRun.status != 'demo'")
    List<TestRegistration> findByUserAndCourseIdExcludingDemo(@Param("user") User user, @Param("courseId") Long courseId);

    /** Check if there's an existing registration for the same user, test, and test date (using IDs). */
    Optional<TestRegistration> findByUserIdAndTestIdAndTestDateId(Long userId, Long testId, Long testDateId);

    /** Duplicate check using a JPQL query to avoid any proxy/reference resolution issues. */
    @Query("SELECT tr FROM TestRegistration tr WHERE tr.user.id = :userId AND tr.test.id = :testId AND tr.testDate.id = :testDateId")
    Optional<TestRegistration> findDuplicateByUserAndTest(@Param("userId") Long userId, @Param("testId") Long testId, @Param("testDateId") Long testDateId);

    /**
     * Check whether a user has any registration for a test date in the future,
     * excluding demo runs, for tests belonging to this course.
     */
    @Query("SELECT COUNT(tr) > 0 FROM TestRegistration tr " +
           "JOIN tr.testDate td " +
           "WHERE tr.user.id = :userId AND tr.test.course.id = :courseId " +
           "AND td.scheduledAt > :now")
    boolean hasFutureRegistration(@Param("userId") Long userId, @Param("courseId") Long courseId, @Param("now") java.time.LocalDateTime now);
}
