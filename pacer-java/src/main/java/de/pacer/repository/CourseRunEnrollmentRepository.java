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

    // Count enrollments for this run excluding staff users and demo-run enrollments.
    // A demo-run enrollment is one where the run's status is 'demo'.
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.courseRun cr " +
           "WHERE cr = :run AND e.user.isStaff = false AND cr.status <> 'demo'")
    long countNonStaffNonDemoByCourseRun(@Param("run") CourseRun courseRun);

    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);

    // Same as above but eagerly loads User so it's accessible outside the transaction.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run ORDER BY e.sequence")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun courseRun);

    // Find all course runs (with details) that a user is enrolled in for a given course, excluding demo runs.
    @Query("SELECT DISTINCT cr FROM CourseRunEnrollment e JOIN e.courseRun cr " +
           "WHERE e.user = :user AND cr.course.id = :courseId AND cr.status <> 'demo'")
    List<CourseRun> findNonDemoRunsForUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    // Find all course runs that a user is enrolled in for a given course (including demo runs).
    @Query("SELECT DISTINCT cr FROM CourseRunEnrollment e JOIN e.courseRun cr " +
           "WHERE e.user = :user AND cr.course.id = :courseId")
    List<CourseRun> findAllRunsForUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    // Count non-demo runs a user is enrolled in for a given course.
    @Query("SELECT COUNT(DISTINCT cr) FROM CourseRunEnrollment e JOIN e.courseRun cr " +
           "WHERE e.user = :user AND cr.course.id = :courseId AND cr.status <> 'demo'")
    long countNonDemoRunsForUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);
}
