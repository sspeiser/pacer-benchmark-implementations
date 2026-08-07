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

    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.testDate WHERE tr.user = :user AND tr.test.course.id = :courseId")
    List<TestRegistration> findByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Find registrations for the given user's non-demo course runs. */
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.testDate td WHERE tr.user = :user AND tr.test.course.id = :courseId AND td.courseRun.status <> 'demo'")
    List<TestRegistration> findByUserAndCourseIdExcludingDemo(@Param("user") User user, @Param("courseId") Long courseId);

    /** Check if a registration already exists for this user/test/date combination. */
    boolean existsByUserAndTestAndTestDate(User user, Test test, TestDate testDate);

    boolean existsByTestDateCourseRunIdAndUser(Long courseRunId, User user);

    /** Find registrations for a test date with user and test eagerly loaded (legacy). */
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.test WHERE tr.testDate = :testDate ORDER BY tr.user.lastName, tr.user.firstName")
    List<TestRegistration> findByTestDateWithDetails(@Param("testDate") TestDate testDate);

    // Eagerly loads user/test so callers can inspect data without open-in-view
    @Query("SELECT tr FROM TestRegistration tr " +
           "JOIN FETCH tr.user u JOIN FETCH tr.test t " +
           "WHERE tr.testDate = :testDate " +
           "ORDER BY u.lastName, u.firstName")
    List<TestRegistration> findByTestDateWithFullDetails(@Param("testDate") TestDate testDate);

    // Eagerly loads user/testDate so callers can check reg.getUser()/reg.getTestDate()
    // without open-in-view; both are otherwise LAZY and their session closes with findById.
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.testDate WHERE tr.id = :id")
    Optional<TestRegistration> findWithTestDateById(@Param("id") Long id);
}
