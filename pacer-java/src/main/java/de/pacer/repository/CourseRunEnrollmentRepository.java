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

    /** Count of enrollments for this run excluding staff-role users. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :run AND e.user.isStaff = false")
    long countNonStaff(@Param("run") CourseRun run);

    /** All runs for the given course. */
    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);

    // Eagerly loads the (otherwise LAZY) user so callers can render its details
    // without open-in-view.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun run);

    /** Finds all enrollments for a user in a course, excluding staff and demo-run enrollments. */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun cr WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.user.isStaff = false AND cr.status != 'demo'")
    List<CourseRunEnrollment> findNonStaffNonDemoByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Counts all runs a user is enrolled in (including demo) for a course. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    long countRunsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    // Returns enrollments for a run, excluding staff users (but including demo if the run itself is demo)
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run AND e.user.isStaff = false")
    List<CourseRunEnrollment> findByCourseRunWithNonStaffUser(@Param("run") CourseRun run);
}
