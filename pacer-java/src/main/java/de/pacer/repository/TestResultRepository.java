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

    /** Return the distinct test-ids for which a user has a passing result (attended + passed). */
    @Query("SELECT DISTINCT reg.test.id FROM TestResult tr " +
           "JOIN tr.testRegistration reg " +
           "WHERE reg.user = :user AND tr.attended = true AND tr.passed = true")
    Set<Long> findPassedTestIdsByUser(@Param("user") User user);
}
