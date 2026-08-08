package de.pacer.repository;

import de.pacer.domain.Test;
import de.pacer.domain.TestDate;
import de.pacer.domain.TestRegistration;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;

public interface TestRegistrationRepository extends JpaRepository<TestRegistration, Long> {
    Optional<TestRegistration> findByUserAndTestAndTestDate(User user, Test test, TestDate testDate);




    Optional<TestRegistration> findByUserAndTest(User user, Test test);

    @Query("SELECT DISTINCT tr FROM TestRegistration tr JOIN FETCH tr.testDate JOIN FETCH tr.test WHERE tr.user = :user AND tr.test.course.id = :courseId")
    List<TestRegistration> findByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    @Query("SELECT tr FROM TestRegistration tr WHERE tr.testDate.courseRun.id = :courseRunId AND tr.user = :user")
    List<TestRegistration> findByUserAndCourseRunId(@Param("user") User user, @Param("courseRunId") Long courseRunId);

    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.test WHERE tr.testDate = :testDate ORDER BY tr.user.lastName, tr.user.firstName")
    List<TestRegistration> findByTestDateWithDetails(@Param("testDate") TestDate testDate);

    boolean existsByTestDateCourseRunIdAndUser(Long courseRunId, User user);

    // Eagerly loads user/testDate so callers can check reg.getUser()/reg.getTestDate()
    // without open-in-view; both are otherwise LAZY and their session closes with findById.
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.user JOIN FETCH tr.testDate WHERE tr.id = :id")
    Optional<TestRegistration> findWithTestDateById(@Param("id") Long id);

    /** Registrations for a user on test dates belonging to specific course runs, with test loaded. */
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.test WHERE tr.user = :user AND tr.testDate.courseRun.id IN :courseRunIds")
    List<TestRegistration> findByUserAndCourseRunIds(@Param("user") User user, @Param("courseRunIds") List<Long> courseRunIds);

    /** Registrations for a user on test dates belonging to specific course runs, with test and testDate loaded. */
    @Query("SELECT tr FROM TestRegistration tr JOIN FETCH tr.test JOIN FETCH tr.testDate WHERE tr.user = :user AND tr.testDate.courseRun.id IN :courseRunIds")
    List<TestRegistration> findByUserAndCourseRunIdsWithDetails(@Param("user") User user, @Param("courseRunIds") List<Long> courseRunIds);

    /**
     * Returns the latest scheduledAt among test dates for which the user has an attended result.
     * Only considers registrations in the given course. Used for "days since last attended".
     */
    @Query("SELECT MAX(tr.testDate.scheduledAt) FROM TestRegistration tr " +
            "WHERE tr.user = :user AND tr.test.course.id = :courseId " +
            "AND EXISTS (SELECT 1 FROM TestResult r WHERE r.testRegistration = tr AND r.attended = true)")
    Optional<LocalDateTime> findLastAttendedScheduledAt(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Checks whether the user has any test registration in this course whose test date is still in the future.
     */
    @Query("SELECT COUNT(tr) > 0 FROM TestRegistration tr " +
            "WHERE tr.user = :user AND tr.test.course.id = :courseId " +
            "AND tr.testDate.scheduledAt > :now")
    boolean hasFutureRegistration(@Param("user") User user, @Param("courseId") Long courseId, @Param("now") LocalDateTime now);

    /**
     * Counts total failed sittings for a user in a course — i.e., attended + graded as fail, across all registrations.
     */
    @Query("SELECT COUNT(tr) FROM TestRegistration tr " +
            "WHERE tr.user = :user AND tr.test.course.id = :courseId " +
            "AND EXISTS (SELECT 1 FROM TestResult r WHERE r.testRegistration = tr AND r.attended = true AND r.passed = false)")
    long countFailedSittings(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Counts failed sittings for a specific test — used for "open failures" of the next test.
     */
    @Query("SELECT COUNT(tr) FROM TestRegistration tr " +
            "WHERE tr.user = :user AND tr.test.id = :testId " +
            "AND EXISTS (SELECT 1 FROM TestResult r WHERE r.testRegistration = tr AND r.attended = true AND r.passed = false)")
    long countFailedSittingsOfTest(@Param("user") User user, @Param("testId") Long testId);

    /**
     * Counts distinct tests for which the user has at least one passing result (attended + passed=true).
     */
    @Query("SELECT COUNT(DISTINCT tr.test.id) FROM TestRegistration tr " +
            "WHERE tr.user = :user AND tr.test.course.id = :courseId " +
            "AND EXISTS (SELECT 1 FROM TestResult r WHERE r.testRegistration = tr AND r.attended = true AND r.passed = true)")
    long countPassedTests(@Param("user") User user, @Param("courseId") Long courseId);
}
