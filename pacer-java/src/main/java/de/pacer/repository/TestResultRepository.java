package de.pacer.repository;

import de.pacer.domain.Course;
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

    // A passing result requires attendance and a recorded pass (AGENTS.md "Domain: Test States");
    // used to find a user's "next not-yet-passed test" across all their registrations for a test.
    @Query("SELECT r.testRegistration.test.id FROM TestResult r " +
           "WHERE r.testRegistration.user = :user AND r.testRegistration.test.course = :course " +
           "AND r.attended = true AND r.passed = true")
    List<Long> findPassedTestIds(@Param("user") User user, @Param("course") Course course);
}
