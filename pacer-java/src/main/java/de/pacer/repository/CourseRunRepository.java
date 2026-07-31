package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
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

    // Fetch enrollments for a specific run ordered by sequence (for display in overview/enroll pages)
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.courseRun.id = :runId ORDER BY e.sequence, e.enrolledAt")
    List<CourseRunEnrollment> findByCourseRunWithOrder(@Param("runId") Long runId);

    // Fetch enrollment with its user so we can show username and email in overview table rows
    @Query("SELECT er FROM CourseRunEnrollment er JOIN FETCH er.user WHERE er.courseRun.id = :runId ORDER BY er.sequence, er.enrolledAt")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("runId") Long runId);

}
