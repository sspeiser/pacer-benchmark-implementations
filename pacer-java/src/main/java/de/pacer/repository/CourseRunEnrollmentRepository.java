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

    /** All enrollments for a user in a course, excluding demo runs. */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status <> 'demo'")
    List<CourseRunEnrollment> findByUserAndCourseIdExcludingDemo(@Param("user") User user, @Param("courseId") Long courseId);

    /** Count of non-demo enrollments for a user in a course. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId AND e.courseRun.status <> 'demo'")
    long countNonDemoByUserAndCourseId(@Param("userId") Long userId, @Param("courseId") Long courseId);

    /** Count of non-staff enrollments for a run (for the Enrolled column on the course-run list). */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.user u WHERE e.courseRun = :run AND u.isStaff = false")
    long countNonStaffByCourseRun(@Param("run") CourseRun run);

    /** Non-staff enrollments for a run (for run overviews), with demo filtering option. */
    @Query("SELECT DISTINCT e FROM CourseRunEnrollment e JOIN FETCH e.user u WHERE e.courseRun = :run AND u.isStaff = false AND (:excludeDemo IS NULL OR e.courseRun.status <> 'demo')")
    List<CourseRunEnrollment> findByCourseRunWithUserExcluding(@Param("run") CourseRun run, @Param("excludeDemo") String excludeDemo);

    long countByCourseRun(CourseRun courseRun);

    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);

    // Eagerly loads the (otherwise LAZY) user so callers can render its details
    // without open-in-view.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun run);

    /** All runs a user is enrolled in for a course. */
    @Query("SELECT DISTINCT e.courseRun FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    List<CourseRun> findRunsForUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    /** All runs of a course (for the move-to-another-run dropdown). */
    @Query("SELECT DISTINCT e.courseRun FROM CourseRunEnrollment e WHERE e.courseRun.course = :course ORDER BY e.courseRun.startDate")
    List<CourseRun> findRunsByCourse(@Param("course") Course course);
}
