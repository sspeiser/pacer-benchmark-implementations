package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Map;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /** Find best result (pass preferred) per test for a user across all non-demo run registrations. */
    @Query("SELECT tr.test.id AS testId, MAX(CASE WHEN r.passed THEN 2 WHEN r.passed = false THEN 1 ELSE 0 END) AS best " +
           "FROM TestResult r JOIN r.testRegistration tr " +
           "WHERE tr.user.id = :userId AND tr.test.course.id = :courseId " +
           "AND tr.testDate.courseRun.status != 'demo' " +
           "GROUP BY tr.test.id")
    List<Map<String, Object>> findBestResultByUserAcrossNonDemoRuns(@Param("userId") Long userId, @Param("courseId") Long courseId);

    /** Same but scoped to a specific run (for demo-run overview). */
    @Query("SELECT tr.test.id AS testId, MAX(CASE WHEN r.passed THEN 2 WHEN r.passed = false THEN 1 ELSE 0 END) AS best " +
           "FROM TestResult r JOIN r.testRegistration tr " +
           "WHERE tr.user.id = :userId AND tr.test.course.id = :courseId " +
           "AND tr.testDate.courseRun.id = :courseRunId " +
           "GROUP BY tr.test.id")
    List<Map<String, Object>> findBestResultByUserInRun(@Param("userId") Long userId, @Param("courseId") Long courseId, @Param("courseRunId") Long courseRunId);

    /** Count registrations for a user across non-demo runs. */
    @Query("SELECT COUNT(tr) FROM TestRegistration tr WHERE tr.user.id = :userId AND tr.test.course.id = :courseId AND tr.testDate.courseRun.status != 'demo'")
    long countRegistrationsByUserAndCourseNonDemo(@Param("userId") Long userId, @Param("courseId") Long courseId);
}
