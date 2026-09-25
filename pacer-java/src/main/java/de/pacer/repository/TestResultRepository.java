package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /** All test results for a user in a course, across all runs. Eager-loads registration and test info. */
    @Query("SELECT trr FROM TestResult trr " +
           "JOIN FETCH trr.testRegistration tr " +
           "JOIN FETCH tr.user u " +
           "JOIN FETCH tr.test t " +
           "WHERE u.id = :userId AND t.course.id = :courseId")
    List<TestResult> findByUserAndCourseId(@Param("userId") Long userId, @Param("courseId") Long courseId);
}
