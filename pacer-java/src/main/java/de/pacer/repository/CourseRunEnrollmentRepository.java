package de.pacer.repository;

import de.pacer.domain.Course;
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

    // Eagerly loads both user and courseRun (needed for the overview pages).
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user JOIN FETCH e.courseRun WHERE e.user = :user AND e.courseRun.course = :course")
    List<CourseRunEnrollment> findByUserAndCourseWithRuns(@Param("user") User user, @Param("course") Course course);

    // Returns the number of enrollments for a specific user across non-demo runs of a course.
    // Used by course-run list to show enrollment counts that exclude demo runs and staff users.
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.courseRun r WHERE r.course = :course AND r.status != 'demo' AND e.user = :user")
    long countNonDemoRunsForUser(@Param("course") Course course, @Param("user") User user);

    // Returns all non-demo runs of a course (used for target-run selection and enrollment counts).
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.status != 'demo' ORDER BY r.startDate")
    List<CourseRun> findNonDemoRunsForCourse(@Param("course") Course course);

    // All runs of a course (used for target-run selection — we exclude current + already-enrolled from results).
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course ORDER BY r.startDate")
    List<CourseRun> findAllRunsForCourse(@Param("course") Course course);

    // Enrollment IDs for a user across a specific course (used to build the set of runs to exclude from moves).
    @Query("SELECT er.courseRun.id FROM CourseRunEnrollment er WHERE er.user = :user AND er.courseRun.course = :course")
    List<Long> findEnrolledCourseRunIds(@Param("user") User user, @Param("course") Course course);

    // Count enrollments for a specific non-demo run (used to build enrollment counts)
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :run")
    long countForNonDemoRun(@Param("run") CourseRun run);
}
