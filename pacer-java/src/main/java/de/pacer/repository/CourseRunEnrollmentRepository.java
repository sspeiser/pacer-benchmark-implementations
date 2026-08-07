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

    /** Count enrollments for this run excluding staff users and demo runs. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.courseRun cr " +
           "WHERE e.courseRun = :run AND e.user.isStaff = false AND cr.status != 'demo'")
    long countNonDemoNonStaffByCourseRun(@Param("run") CourseRun run);

    /** Find all runs a user is enrolled in (excluding demo runs), eagerly loading courseRun. */
    @Query("SELECT DISTINCT cr FROM CourseRunEnrollment e JOIN FETCH e.courseRun cr " +
           "WHERE e.user = :user AND cr.status != 'demo'")
    List<CourseRun> findDistinctNonDemoRunsByUser(@Param("user") User user);

    /** Count non-demo run enrollments for this user in this course. */
    @Query("SELECT COUNT(DISTINCT e.courseRun.id) FROM CourseRunEnrollment e " +
           "WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    long countDistinctNonDemoRunsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Find course runs by their IDs (with instructor fetch) — for move target dropdown. */
    @Query("SELECT DISTINCT cr FROM CourseRunEnrollment e JOIN FETCH e.courseRun cr " +
           "WHERE e.user = :user")
    List<CourseRun> findDistinctEnrolledRunsByUser(@Param("user") User user);

    /** Remove specific enrollment (delete by ID). Used for move operation. */
    void deleteById(Long id);
}
