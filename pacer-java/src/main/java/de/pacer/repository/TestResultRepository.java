package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /** Find the test ids a user has passed (attended + graded pass) within a course. */
    @Query("SELECT treg.test.id FROM TestResult tr " +
           "JOIN tr.testRegistration treg " +
           "WHERE treg.user = :user AND tr.attended = true AND tr.passed = true AND treg.test.course.id = :courseId")
    List<Long> findPassedTestIdsByUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);
}
