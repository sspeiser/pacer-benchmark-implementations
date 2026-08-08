package de.pacer.repository;

import de.pacer.domain.Test;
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

    @Query("SELECT tr FROM TestResult tr WHERE tr.testRegistration.id IN :registrationIds")
    List<TestResult> findByTestRegistrationIdIn(@Param("registrationIds") java.util.List<Long> registrationIds);

    /** Tests for which the user has at least one passing result in the course. */
    @Query("SELECT DISTINCT tr.testRegistration.test FROM TestResult tr " +
            "WHERE tr.passed = true AND tr.attended = true " +
            "AND tr.testRegistration.user = :user " +
            "AND tr.testRegistration.test.course.id = :courseId")
    List<Test> findPassedTests(@Param("user") User user, @Param("courseId") Long courseId);
}
