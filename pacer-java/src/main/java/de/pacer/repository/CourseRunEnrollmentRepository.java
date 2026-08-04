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

    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);

    // Eagerly loads the (otherwise LAZY) user so callers can render its details
    // without open-in-view.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun run);

    // Non-demo enrollments for a user in a course, eagerly loading the course run.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user JOIN FETCH e.courseRun WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status <> 'demo'")
    List<CourseRunEnrollment> findByUserAndCourseIdExcludingDemo(@Param("user") User user, @Param("courseId") Long courseId);

    // Count distinct non-staff participants enrolled in a specific run.
    @Query("SELECT COUNT(DISTINCT e.id) FROM CourseRunEnrollment e JOIN e.user u WHERE e.courseRun.id = :runId AND u.isStaff = false")
    long countNonStaffByCourseRun(@Param("runId") Long runId);

    // All enrollments for a user in a course, with the run status loaded (for demo filtering).
    @Query("SELECT DISTINCT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.user = :user AND e.courseRun.course.id = :courseId ORDER BY e.sequence")
    List<CourseRunEnrollment> findByUserAndCourseIdWithRun(@Param("user") User user, @Param("courseId") Long courseId);
}
