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

    @Query("SELECT tr FROM TestResult tr WHERE tr.testRegistration.id = :registrationId")
    Optional<TestResult> findByIdByRegistration(@Param("registrationId") Long registrationId);

    /** Find all test results where the result's test_registration belongs to any of the given course runs */
    @Query("SELECT tr FROM TestResult tr JOIN tr.testRegistration reg WHERE reg.testDate.courseRun.id IN :courseRunIds")
    List<TestResult> findByCourseRunIdsIn(@Param("courseRunIds") List<Long> courseRunIds);

    /** Find test results for a participant's test registrations within the given course runs */
    @Query("SELECT tr FROM TestResult tr JOIN tr.testRegistration reg WHERE reg.user.id = :userId AND reg.testDate.courseRun.id IN :courseRunIds")
    List<TestResult> findByUserIdAndCourseRunIdsIn(@Param("userId") Long userId, @Param("courseRunIds") List<Long> courseRunIds);

    /** Find test results for registrations in the given list of IDs */
    @Query("SELECT tr FROM TestResult tr WHERE tr.testRegistration.id IN :registrationIds")
    List<TestResult> findByTestRegistrationIdsIn(@Param("registrationIds") List<Long> registrationIds);
}
