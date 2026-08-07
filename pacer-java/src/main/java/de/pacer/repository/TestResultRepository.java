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

    /** Find the IDs of all tests for which the user has a passing result (attended + passed=true). */
    @Query("SELECT DISTINCT tr.test.id FROM TestResult res " +
           "JOIN res.testRegistration tr " +
           "WHERE tr.user = :user AND res.attended = true AND res.passed = true")
    Set<Long> findPassedTestIdsByUser(@Param("user") User user);
}
