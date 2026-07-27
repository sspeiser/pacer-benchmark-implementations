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

    /** Find all distinct user IDs enrolled in runs whose status matches (e.g. "demo"). */
    @Query("SELECT DISTINCT e.user.id FROM CourseRunEnrollment e WHERE e.courseRun.status = :status AND e.courseRun.course.id = :courseId")
    List<Long> findUserIdsInRunsByStatus(@Param("status") String status, @Param("courseId") Long courseId);

    /** Count enrollments for a run excluding staff users and users enrolled in any demo run of the course. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun.id = :courseRunId AND e.user.isStaff = false AND e.user.id NOT IN (SELECT DISTINCT e2.user.id FROM CourseRunEnrollment e2 WHERE e2.courseRun.status = 'demo' AND e2.courseRun.course.id = :courseId)")
    long countByCourseRunExcludingStaffAndDemo(@Param("courseRunId") Long courseRunId, @Param("courseId") Long courseId);
}
