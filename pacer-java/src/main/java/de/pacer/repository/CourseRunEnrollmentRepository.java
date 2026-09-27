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

    // Eagerly loads user so the overview/template can render without open-in-view
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun courseRun);

    /** Count non-demo enrollments for a run. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :run AND e.courseRun.status <> 'demo'")
    long countNonDemoByCourseRun(@Param("run") CourseRun courseRun);

    /** Count distinct non-staff users enrolled in a run. Used for the Enrolled column on course-run list (Requirement 6). */
    @Query("SELECT COUNT(DISTINCT e) FROM CourseRunEnrollment e WHERE e.courseRun = :run AND e.user.isStaff = false")
    long countNonStaffByCourseRun(@Param("run") CourseRun courseRun);

    /** Count distinct users enrolled in non-demo runs of a course (for Enrolled column on course-run list). */
    @Query("SELECT COUNT(DISTINCT e.user) FROM CourseRunEnrollment e WHERE e.courseRun.course.id = :courseId AND e.courseRun.status <> 'demo'")
    long countNonDemoEnrolledUsersByCourseId(@Param("courseId") Long courseId);

    /** Find all non-demo enrollments for a user in a course. */
    @Query("SELECT e FROM CourseRunEnrollment e " +
            "JOIN FETCH e.courseRun cr " +
            "JOIN FETCH e.user " +
            "WHERE e.user = :user AND e.courseRun.course.id = :courseId AND cr.status <> 'demo'")
    List<CourseRunEnrollment> findNonDemoByUserAndCourseId(
            @Param("user") User user, @Param("courseId") Long courseId);
}
