package de.pacer.repository;

import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseRunEnrollment;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;
import java.util.Set;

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

    /** Count enrollments in a run, excluding staff users and demo-run enrollments. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.user u " +
           "WHERE e.courseRun = :courseRun AND u.isStaff = false AND e.courseRun.status != 'demo'")
    long countNonStaffNonDemoByCourseRun(@Param("courseRun") CourseRun courseRun);

    /** Find all enrollment run IDs for a user, excluding demo runs. */
    @Query("SELECT e.courseRun.id FROM CourseRunEnrollment e " +
           "WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    Set<Long> findNonDemoRunIdsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Count distinct non-demo runs a user is enrolled in for a course. */
    @Query("SELECT COUNT(DISTINCT e.courseRun.id) FROM CourseRunEnrollment e " +
           "WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    long countNonDemoRunsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Find enrollments for a run where the user is not staff and the run is not demo. */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user " +
           "WHERE e.courseRun = :run AND e.user.isStaff = false AND e.courseRun.status != 'demo'")
    List<CourseRunEnrollment> findNonStaffNonDemoByCourseRunWithUser(@Param("run") CourseRun run);
}
