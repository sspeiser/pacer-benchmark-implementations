package de.pacer.repository;

import de.pacer.domain.CourseRun;
import de.pacer.domain.TestDate;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface TestDateRepository extends JpaRepository<TestDate, Long> {
    List<TestDate> findByCourseRunOrderByScheduledAt(CourseRun courseRun);

    void deleteByCourseRun(CourseRun courseRun);

    // Eagerly loads courseRun/course so callers can check td.getCourseRun().getCourse()
    // without open-in-view; courseRun is otherwise LAZY and its session closes with findById.
    @Query("SELECT td FROM TestDate td JOIN FETCH td.courseRun cr JOIN FETCH cr.course WHERE td.id = :id")
    Optional<TestDate> findWithCourseRunById(@Param("id") Long id);

    /** Find test dates for a course run by run ID (avoids needing the CourseRun entity). */
    @Query("SELECT td FROM TestDate td WHERE td.courseRun.id = :runId ORDER BY td.scheduledAt")
    List<TestDate> findByCourseRunIdOrderByScheduledAt(@Param("runId") Long runId);
}
