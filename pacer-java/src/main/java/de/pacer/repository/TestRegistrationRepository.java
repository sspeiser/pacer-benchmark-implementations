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

    /** Like findByUserAndCourseId but also eagerly fetches the test relation for student detail page. */
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.testDate JOIN FETCH tr.test WHERE tr.user = :user AND tr.test.course.id = :courseId ORDER BY tr.testDate.scheduledAt")
    List<TestRegistration> findByUserAndCourseIdWithDetails(@Param("user") User user, @Param("courseId") Long courseId);

    @Query("SELECT tr FROM TestRegistration tr WHERE tr.testDate.courseRun.id = :courseRunId AND tr.user = :user")
    List<TestRegistration> findByUserAndCourseRunId(@Param("user") User user, @Param("courseRunId") Long courseRunId);

    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.test WHERE tr.testDate = :testDate ORDER BY tr.user.lastName, tr.user.firstName")
    List<TestRegistration> findByTestDateWithDetails(@Param("testDate") TestDate testDate);

    boolean existsByTestDateCourseRunIdAndUser(Long courseRunId, User user);

    /** Count distinct test running numbers a user has registered across all runs of the course. */
    @Query("SELECT COUNT(DISTINCT reg.test.runningNumber) FROM TestRegistration reg " +
           "WHERE reg.user = :user AND reg.testDate.courseRun.course.id = :courseId")
    long countDistinctRegisteredTestsForUser(@Param("user") User user, @Param("courseId") Long courseId);

    // Eagerly loads user/testDate so callers can check reg.getUser()/reg.getTestDate()
    // without open-in-view; both are otherwise LAZY and their session closes with findById.
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.testDate WHERE tr.id = :id")
    Optional<TestRegistration> findWithTestDateById(@Param("id") Long id);

    /**
     * Returns true if the user has any test registration whose scheduled date is in the future.
     */
    @Query(value = "SELECT CASE WHEN COUNT(*) > 0 THEN 1 ELSE 0 END FROM test_registrations tr " +
           "JOIN test_dates td ON td.id = tr.test_date_id " +
           "JOIN course_runs cr ON cr.id = td.course_run_id " +
           "WHERE tr.user_id = :userId AND cr.course_id = :courseId " +
           "AND strftime('%Y-%m-%d %H:%M:%S', td.scheduled_at) > datetime('now')",
           nativeQuery = true)
    int hasUpcomingRegistration(@Param("courseId") Long courseId, @Param("userId") Long userId);
}
