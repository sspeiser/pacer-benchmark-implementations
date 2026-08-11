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

    // Find all registrations for a specific test by a user across all runs, with details loaded.
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.testDate WHERE tr.user.id = :userId AND tr.test.id = :testId")
    List<TestRegistration> findByUserIdAndTestId(@Param("userId") Long userId, @Param("testId") Long testId);

    // All registrations within a specific course run, with user and test date loaded.
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.testDate WHERE tr.testDate.courseRun.id = :courseRunId")
    List<TestRegistration> findByCourseRunIdWithAllDetails(@Param("courseRunId") Long courseRunId);

    // All registrations for a user in a course (across all runs), with test date loaded.
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.testDate WHERE tr.user.id = :userId AND tr.test.course.id = :courseId")
    List<TestRegistration> findByUserIdAndCourseIdWithTestDate(@Param("userId") Long userId, @Param("courseId") Long courseId);
}
