package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /** Count all failed sittings (attended + graded fail) for a user in a course, excluding Demo runs. */
    @Query("SELECT COUNT(tr) FROM TestResult tr "
            + "JOIN tr.testRegistration reg "
            + "JOIN reg.testDate td "
            + "WHERE reg.user.id = :userId AND reg.test.course.id = :courseId "
            + "AND tr.attended = true AND tr.passed = false "
            + "AND (td.courseRun.status IS NULL OR td.courseRun.status <> 'demo')")
    long countFailedSittingsByUserAndCourse(@Param("userId") Long userId, @Param("courseId") Long courseId);

    /** Count failed sittings of a specific test for a user, excluding Demo runs. */
    @Query("SELECT COUNT(tr) FROM TestResult tr "
            + "JOIN tr.testRegistration reg "
            + "JOIN reg.testDate td "
            + "WHERE reg.user.id = :userId AND reg.test.id = :testId "
            + "AND tr.attended = true AND tr.passed = false "
            + "AND (td.courseRun.status IS NULL OR td.courseRun.status <> 'demo')")
    long countFailedSittingsByUserAndTest(@Param("userId") Long userId, @Param("testId") Long testId);

    /** The most recent date the user attended a test, excluding Demo runs. */
    @Query("SELECT MAX(td.scheduledAt) FROM TestResult tr "
            + "JOIN tr.testRegistration reg "
            + "JOIN reg.testDate td "
            + "WHERE reg.user.id = :userId AND reg.test.course.id = :courseId "
            + "AND tr.attended = true "
            + "AND (td.courseRun.status IS NULL OR td.courseRun.status <> 'demo')")
    Optional<LocalDateTime> findLastAttendedDateByUserAndCourse(@Param("userId") Long userId, @Param("courseId") Long courseId);

    /** Check if user has any passed result for a given test, excluding Demo runs. */
    @Query("SELECT COUNT(tr) > 0 FROM TestResult tr "
            + "JOIN tr.testRegistration reg "
            + "JOIN reg.testDate td "
            + "WHERE reg.user.id = :userId AND reg.test.id = :testId "
            + "AND tr.attended = true AND tr.passed = true "
            + "AND (td.courseRun.status IS NULL OR td.courseRun.status <> 'demo')")
    boolean hasPassedTest(@Param("userId") Long userId, @Param("testId") Long testId);
}
