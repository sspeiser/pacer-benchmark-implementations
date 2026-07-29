package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.Optional;
import java.util.Set;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /** Find the running numbers of tests the user has a passing result for (attended AND passed). */
    @Query("SELECT DISTINCT t.runningNumber FROM TestResult tr " +
            "JOIN tr.testRegistration reg " +
            "JOIN reg.test t " +
            "WHERE reg.user.id = :userId " +
            "AND t.course.id = :courseId " +
            "AND tr.attended = true " +
            "AND tr.passed = true")
    Set<Integer> findPassedRunningNumbersByUserAndCourse(
            @Param("userId") Long userId,
            @Param("courseId") Long courseId);
}
