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

    /** Counts the number of course runs a user is enrolled in for a given course,
     * excluding Demo runs (status='demo') and including all enrollments regardless of staff status. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId " +
           "AND e.courseRun.status != 'demo'")
    long countNonDemoEnrollmentsByUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    /** Find all non-Demo run enrollments for a user in a course (for cross-run progress aggregation). */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.user = :user AND e.courseRun.course.id = :courseId " +
           "AND e.courseRun.status != 'demo' ORDER BY e.enrolledAt")
    List<CourseRunEnrollment> findNonDemoEnrollmentsByUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    /** Find runs a user is NOT enrolled in (for move functionality). */
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.id NOT IN " +
           "(SELECT e.courseRun.id FROM CourseRunEnrollment e WHERE e.user = :user)")
    List<CourseRun> findRunsUserNotEnrolledIn(@Param("course") Course course, @Param("user") User user);

    /** Find runs a user is enrolled in for a given course (for checking existing enrollments). */
    @Query("SELECT DISTINCT e.courseRun FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    List<CourseRun> findEnrolledRunsByUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);
}
