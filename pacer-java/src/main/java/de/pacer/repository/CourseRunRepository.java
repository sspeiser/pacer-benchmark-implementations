package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface CourseRunRepository extends JpaRepository<CourseRun, Long> {
    List<CourseRun> findByCourseOrderByStartDate(Course course);
    List<CourseRun> findByCourseAndEnrollmentOpenTrue(Course course);

    // Eagerly loads the (nullable) instructor so the list can render its username
    // without open-in-view; instructor is otherwise LAZY.
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course")
    List<CourseRun> findByCourseWithInstructor(@Param("course") Course course);

    // Eagerly loads course (and the nullable instructor) so callers can read them
    // without open-in-view; both are otherwise LAZY and their session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    /** Find non-demo runs of a course that a user is not enrolled in (for move destinations). */
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course.id = :courseId AND r.status != 'demo' AND r.id NOT IN (SELECT e.courseRun.id FROM CourseRunEnrollment e WHERE e.user = :user)")
    List<CourseRun> findNonDemoRunsNotEnrolledByUser(@Param("courseId") Long courseId, @Param("user") User user);

    /** Count enrollments for a run, excluding staff users and demo-run enrollments. Demo runs are excluded at the run level so this is only relevant for filtering out staff. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.user u WHERE e.courseRun = :run AND NOT u.isStaff")
    long countNonStaffByCourseRun(@Param("run") CourseRun courseRun);
}
