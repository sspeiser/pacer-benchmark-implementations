package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.Optional;
import java.util.Set;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /**
     * Returns the set of distinct test running numbers that a user has passed across all
     * their course runs. Only considers results where attended = true AND passed = true
     * and only includes test registrations whose TestDate belongs to the same course (courseId).
     */
    @Query("SELECT DISTINCT reg.test.runningNumber FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "JOIN reg.testDate td " +
           "WHERE reg.user = :user AND td.courseRun.course.id = :courseId AND tr.attended = true AND tr.passed = true")
    Set<Integer> findPassedTestNumbersByUser(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Returns the set of distinct test running numbers that a user has failed across all
     * their course runs. Only considers results where attended = true AND passed = false
     * and only includes test registrations whose TestDate belongs to the same course (courseId).
     */
    @Query("SELECT DISTINCT reg.test.runningNumber FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "JOIN reg.testDate td " +
           "WHERE reg.user = :user AND td.courseRun.course.id = :courseId AND tr.attended = true AND tr.passed = false")
    Set<Integer> findFailedTestNumbersByUser(@Param("user") User user, @Param("courseId") Long courseId);
}
