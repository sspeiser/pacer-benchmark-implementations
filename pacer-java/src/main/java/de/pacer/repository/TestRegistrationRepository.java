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

    // Every registration for a participant in a course, with the test and test
    // date eagerly loaded, across every run (including Demo runs). Used by the
    // student-detail page's whole-history test history.
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.test JOIN FETCH tr.testDate " +
           "WHERE tr.user = :user AND tr.test.course.id = :courseId")
    List<TestRegistration> findByUserAndCourseIdWithDetails(@Param("user") User user, @Param("courseId") Long courseId);

    // Same as findByUserAndCourseId but only registrations whose test date belongs to a
    // non-Demo course run: a Demo-run enrollment never contributes to a participant's
    // progression figures (cross-run aggregation excludes it).
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.test JOIN FETCH tr.testDate td JOIN td.courseRun r " +
           "WHERE tr.user = :user AND tr.test.course.id = :courseId AND (r.status IS NULL OR r.status != 'demo')")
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
}
