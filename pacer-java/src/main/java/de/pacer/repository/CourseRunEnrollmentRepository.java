package de.pacer.repository;

import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseRunEnrollment;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;
import java.util.Set;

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

    /** Count enrollments in a run whose users are NOT staff. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e " +
           "WHERE e.courseRun = :run AND e.user.isStaff = false")
    long countNonStaffByCourseRun(@Param("run") CourseRun run);

    /** Return the set of course-run IDs a user is enrolled in for a given course. */
    @Query("SELECT e.courseRun.id FROM CourseRunEnrollment e " +
           "WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId")
    Set<Long> findCourseRunIdsByUserIdAndCourseId(@Param("userId") Long userId, @Param("courseId") Long courseId);

    /** Number of non-demo runs a user is enrolled in (for the given course). */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e " +
           "WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId " +
           "AND ('demo' IS NULL OR 'demo' != LOWER(e.courseRun.status))")
    long countNonDemoByUserIdAndCourseId(@Param("userId") Long userId, @Param("courseId") Long courseId);

    /** All course runs for a course whose status is not 'demo'. */
    @Query("SELECT r FROM CourseRun r " +
           "WHERE r.course.id = :courseId AND ('demo' IS NULL OR 'demo' != LOWER(r.status))")
    List<CourseRun> findNonDemoByCourseId(@Param("courseId") Long courseId);
}
