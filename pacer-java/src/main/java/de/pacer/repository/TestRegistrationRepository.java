package de.pacer.repository;

import de.pacer.domain.Test;
import de.pacer.domain.TestDate;
import de.pacer.domain.TestRegistration;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.LocalDateTime;

import java.util.List;
import java.util.Optional;

public interface TestRegistrationRepository extends JpaRepository<TestRegistration, Long> {
    Optional<TestRegistration> findByUserAndTestAndTestDate(User user, Test test, TestDate testDate);

    Optional<TestRegistration> findByUserAndTest(User user, Test test);

    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.testDate WHERE tr.user = :user AND tr.test.course.id = :courseId")
    List<TestRegistration> findByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    // Fetches the test so callers can group by test number without open-in-view; used to
    // work out a participant's next not-yet-passed test on the record-results page.
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.test WHERE tr.user = :user AND tr.test.course.id = :courseId")
    List<TestRegistration> findByUserAndCourseIdWithTest(@Param("user") User user, @Param("courseId") Long courseId);

    // Course progress aggregates test results across every non-Demo run the user is
    // enrolled in (Requirements 2 & 6); the test and its run are fetched so callers can
    // group by test number and skip Demo-run results without open-in-view.
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.testDate td JOIN FETCH td.courseRun cr JOIN FETCH tr.test "
            + "WHERE tr.user = :user AND tr.test.course.id = :courseId AND (cr.status IS NULL OR cr.status <> 'demo')")
    List<TestRegistration> findByUserAndCourseIdExcludingDemo(@Param("user") User user, @Param("courseId") Long courseId);

    @Query("SELECT tr FROM TestRegistration tr WHERE tr.testDate.courseRun.id = :courseRunId AND tr.user = :user")
    List<TestRegistration> findByUserAndCourseRunId(@Param("user") User user, @Param("courseRunId") Long courseRunId);

    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.test WHERE tr.testDate = :testDate ORDER BY tr.user.lastName, tr.user.firstName")
    List<TestRegistration> findByTestDateWithDetails(@Param("testDate") TestDate testDate);

    boolean existsByTestDateCourseRunIdAndUser(Long courseRunId, User user);

    // Eagerly loads user/testDate so callers can check reg.getUser()/reg.getTestDate()
    // without open-in-view; both are otherwise LAZY and their session closes with findById.
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.testDate WHERE tr.id = :id")
    Optional<TestRegistration> findWithTestDateById(@Param("id") Long id);

    /** Check if user has any registration for a future date in this course, excluding Demo runs. */
    @Query("SELECT COUNT(tr) > 0 FROM TestRegistration tr "
            + "JOIN tr.testDate td "
            + "WHERE tr.user.id = :userId AND tr.test.course.id = :courseId "
            + "AND td.scheduledAt > :now "
            + "AND (td.courseRun.status IS NULL OR td.courseRun.status <> 'demo')")
    boolean hasFutureRegistration(@Param("userId") Long userId, @Param("courseId") Long courseId, @Param("now") LocalDateTime now);
}
