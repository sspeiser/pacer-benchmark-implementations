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

    @Query("SELECT tr.testRegistration.test.id FROM TestResult tr " +
           "WHERE tr.testRegistration.user.id = :userId " +
           "AND tr.testRegistration.test.course.id = :courseId " +
           "AND tr.attended = true AND tr.passed = true")
    List<Long> findPassedTestIdsByUserAndCourse(@Param("userId") Long userId,
                                                 @Param("courseId") Long courseId);
}
