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

    @Query("SELECT tr FROM TestRegistration tr WHERE tr.testDate.courseRun.id = :courseRunId AND tr.user = :user")
    List<TestRegistration> findByUserAndCourseRunId(@Param("user") User user, @Param("courseRunId") Long courseRunId);

    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.test WHERE tr.testDate = :testDate ORDER BY tr.user.lastName, tr.user.firstName")
    List<TestRegistration> findByTestDateWithDetails(@Param("testDate") TestDate testDate);

    boolean existsByTestDateCourseRunIdAndUser(Long courseRunId, User user);

    // Eagerly loads user/testDate so callers can check reg.getUser()/reg.getTestDate()
    // without open-in-view; both are otherwise LAZY and their session closes with findById.
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.testDate WHERE tr.id = :id")
    Optional<TestRegistration> findWithTestDateById(@Param("id") Long id);

    // Loads test registrations with testDate + courseRun so callers can inspect
    // the run's status (Demo vs non-Demo) without open-in-view.
    @Query("SELECT DISTINCT tr FROM TestRegistration tr JOIN FETCH tr.testDate td JOIN FETCH td.courseRun WHERE tr.user = :user AND tr.test.course.id = :courseId")
    List<TestRegistration> findWithTestDateAndCourseRunByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Find the most recent attended test date for a user in a course. */
    @Query("SELECT MAX(tr.testDate.scheduledAt) FROM TestRegistration tr " +
           "JOIN TestResult trr WITH trr.testRegistration = tr " +
           "WHERE tr.user = :user AND tr.test.course.id = :courseId AND trr.attended = true")
    Optional<LocalDateTime> findLastAttendedTestDateByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Find registrations for a user in a course that have a future scheduled date. */
    @Query("SELECT COUNT(tr) FROM TestRegistration tr " +
           "JOIN tr.testDate td JOIN tr.test t " +
           "WHERE tr.user = :user AND t.course.id = :courseId AND td.scheduledAt > :now")
    long countFutureRegistrationsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId, @Param("now") LocalDateTime now);
}
