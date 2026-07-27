package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;

import java.util.List;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /**
     * Find all test results for a given user and course, eagerly loading the
     * registration chain (registration -> test) so we can aggregate by running number.
     */
    @Query("SELECT tr FROM TestResult tr " +
           "JOIN FETCH tr.testRegistration reg " +
           "JOIN FETCH reg.test t " +
           "WHERE reg.user.id = :userId AND t.course.id = :courseId")
    List<TestResult> findByUserIdAndCourseId(Long userId, Long courseId);
}
