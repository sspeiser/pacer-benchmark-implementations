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

    // Enrolled count excluding staff-role users (Requirement 6).
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :run AND e.user.isStaff = false")
    long countNonStaffByCourseRun(@Param("run") CourseRun run);

    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);

    // Eagerly loads the (otherwise LAZY) user so callers can render its details
    // without open-in-view.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun run);

    /** Fetch all enrollments for a user in this course, excluding Demo runs. */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.user = :user AND (e.user.isStaff = false OR e.courseRun.status IS NULL) ORDER BY e.sequence")
    List<CourseRunEnrollment> findActiveByUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    /** Fetch all enrollments for a non-staff user in this course. */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.user = :user AND (e.user.isStaff = false OR e.courseRun.status IS NULL) ORDER BY e.sequence, e.courseRun.startDate")
    List<CourseRunEnrollment> findAllActiveOrders(@Param("user") User user, @Param("courseId") Long courseId);
}
