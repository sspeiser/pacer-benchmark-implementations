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

    /** Count of non-demo course runs that the user is enrolled in for this course. */
    @Query("SELECT COUNT(DISTINCT e.courseRun) FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    long countActiveRunsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Enrollments for a run, excluding staff users. */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run AND NOT e.user.isStaff")
    List<CourseRunEnrollment> findNonStaffByCourseRunWithUser(@Param("run") CourseRun run);

    /** Count of non-staff enrollments for a course run. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.user u WHERE e.courseRun = :run AND NOT u.isStaff")
    long countNonStaffByCourseRun(@Param("run") CourseRun run);

    /** Runs for a course, eagerly loading course run details. */
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course.id = :courseId AND r.status != 'demo'")
    List<CourseRun> findActiveRunsByCourseId(@Param("courseId") Long courseId);

    /** All runs (including demo) for a course with instructor loaded. */
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course.id = :courseId")
    List<CourseRun> findAllRunsByCourseId(@Param("courseId") Long courseId);

    /** Check if user is enrolled in the given run (without loading full entity). */
    @Query("SELECT COUNT(e) > 0 FROM CourseRunEnrollment e WHERE e.user.id = :userId AND e.courseRun.id = :runId")
    boolean existsByUserIdAndCourseRunId(@Param("userId") Long userId, @Param("runId") Long runId);

    /** Enrollments for a user (with course-run eagerly loaded), excluding demo runs. */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    List<CourseRunEnrollment> findActiveEnrollmentsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Enrollments for a user within their enrollment runs that include test dates; needed to fetch test registrations */
    @Query("SELECT DISTINCT e.courseRun.id FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    List<Long> findActiveCourseRunIdsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);
}
