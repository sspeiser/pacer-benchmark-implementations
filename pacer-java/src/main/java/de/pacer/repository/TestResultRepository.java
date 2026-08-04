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

    // Find all results for a user's registrations of a specific test (across all runs).
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.testDate WHERE tr.user.id = :userId AND tr.test.id = :testId")
    List<TestRegistration> findRegistrationsByUserIdAndTestId(@Param("userId") Long userId, @Param("testId") Long testId);

    // Find distinct test IDs that have any registration for a user within enrollments of a given course.
    @Query("SELECT DISTINCT tr.test.id FROM TestRegistration tr WHERE tr.user.id = :userId AND tr.test.course.id = :courseId")
    List<Long> findDistinctTestIdsByUserAndCourseId(@Param("userId") Long userId, @Param("courseId") Long courseId);
}
