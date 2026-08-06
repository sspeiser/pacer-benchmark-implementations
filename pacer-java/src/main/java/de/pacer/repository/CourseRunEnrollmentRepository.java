package de.pacer.repository;

import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseRunEnrollment;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface CourseRunEnrollmentRepository extends JpaRepository<CourseRunEnrollment, Long> {
    Optional<CourseRunEnrollment> findByUserAndCourseRun(User user, CourseRun courseRun);

    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    List<CourseRunEnrollment> findByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    long countByCourseRun(CourseRun courseRun);

    /** Count enrollment rows for a run, excluding Demo-run participants. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.courseRun r WHERE r.id = :runId AND r.status != 'demo'")
    long countByCourseRunWithDemoExcluded(@Param("runId") Long runId);

    /** Count enrollment rows for a user across their non-Demo runs in the given course. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.courseRun r WHERE e.user = :user AND r.course.id = :courseId AND r.status != 'demo'")
    long countActive_enrollments(@Param("user") User user, @Param("courseId") Long courseId);

    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);

    // Eagerly loads the (otherwise LAZY) user so callers can render its details
    // without open-in-view.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun run);
}
