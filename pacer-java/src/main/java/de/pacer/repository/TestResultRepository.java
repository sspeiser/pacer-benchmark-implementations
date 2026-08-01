package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;

import java.util.List;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    @Query(value = "SELECT tr.id, tr.points, t.running_number " +
               "FROM test_results tr " +
               "JOIN test_registrations tstreg ON tr.test_registration_id = tstreg.id " +
               "JOIN tests t ON tstreg.test_id = t.id " +
               "WHERE tr.score IS NULL AND tr.points IS NOT NULL", nativeQuery = true)
    List<Object[]> findUnmigratedResults();
}
