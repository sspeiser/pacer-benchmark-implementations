package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import org.springframework.data.jpa.repository.JpaRepository;

import org.springframework.data.jpa.repository.Query;

import java.util.List;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    @Query("SELECT r FROM TestResult r JOIN FETCH r.testRegistration tr JOIN FETCH tr.test")
    List<TestResult> findAllWithDetails();
}
