package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    // Every result for a participant in a course, with the linked registration
    // eagerly loaded, across every run (including Demo runs). Used by the
    // student-detail page's whole-history test history.
    @Query("SELECT res FROM TestResult res JOIN FETCH res.testRegistration tr " +
           "WHERE tr.user = :user AND tr.test.course.id = :courseId")
    List<TestResult> findByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    // All results for a participant in a course, restricted to test dates belonging to a
    // non-Demo course run, so per-student figures stay consistent with the cross-run
    // aggregation (a Demo-run enrollment never contributes to progression).
    @Query("SELECT res FROM TestResult res JOIN FETCH res.testRegistration tr JOIN tr.testDate td JOIN td.courseRun r " +
           "WHERE tr.user = :user AND tr.test.course.id = :courseId AND (r.status IS NULL OR r.status != 'demo')")
    List<TestResult> findByUserAndCourseIdExcludingDemo(@Param("user") User user, @Param("courseId") Long courseId);
}
