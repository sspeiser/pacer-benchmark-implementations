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
     * Fetch all test results that still have a non-null legacy points value,
     * along with the associated test's running_number.
     */
    @Query(value = "SELECT tr.id as result_id, t.running_number as test_number, tr.points as points " +
           "FROM test_results tr " +
           "JOIN test_registrations reg ON tr.test_registration_id = reg.id " +
           "JOIN tests t ON reg.test_id = t.id " +
           "WHERE tr.points IS NOT NULL", nativeQuery = true)
    List<Object[]> findUnmigratedNative();
}
