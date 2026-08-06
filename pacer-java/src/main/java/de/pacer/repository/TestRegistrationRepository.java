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
import java.util.Set;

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

    /** Find test registrations across all non-demo runs for a user in a course.
     * Eagerly loads test and testDate to avoid LazyInitializationException. */
    @Query("SELECT DISTINCT tr FROM TestRegistration tr JOIN FETCH tr.test t JOIN FETCH tr.testDate td " +
           "WHERE tr.user = :user AND tr.test.course.id = :courseId " +
           "AND (td.courseRun.status IS NULL OR NOT td.courseRun.status = 'demo')")
    List<TestRegistration> findNonDemoByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Count non-demo test registrations for a user in a course (distinct test IDs). */
    @Query("SELECT COUNT(DISTINCT tr.test.id) FROM TestRegistration tr JOIN tr.testDate td " +
           "WHERE tr.user = :user AND tr.test.course.id = :courseId " +
           "AND (td.courseRun.status IS NULL OR NOT td.courseRun.status = 'demo')")
    long countDistinctNonDemoTestIdsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Find test IDs the user has a passing result for. A passing result requires attendance and passed=true. */
    @Query("SELECT DISTINCT tr.test.id FROM TestRegistration tr " +
           "JOIN TestResult r ON r.testRegistration.id = tr.id " +
           "WHERE tr.user = :user AND r.attended = true AND r.passed = true")
    Set<Long> findPassedTestIdsByUser(@Param("user") User user);

    /** Check if a registration already exists for the given user, test and test date. */
    boolean existsByUserAndTestAndTestDate(User user, Test test, TestDate testDate);

    /** Find test registrations with result across all runs, eagerly loading test and testDate. */
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.test JOIN FETCH tr.testDate WHERE tr.user = :user AND tr.test.course.id = :courseId")
    List<TestRegistration> findWithTestAndTestDateByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);
}
