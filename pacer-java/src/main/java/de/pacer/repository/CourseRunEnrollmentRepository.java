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

    /** Count of non-Demo enrollments for a user in a course (across all runs). */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    long countNonDemoByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Set of run IDs a user is enrolled in (any status). */
    @Query("SELECT DISTINCT e.courseRun.id FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    Set<Long> findCourseRunIdsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Runs that a user is NOT enrolled in (for move-target selection). */
    @Query("SELECT r FROM CourseRun r WHERE r.course.id = :courseId AND r.id NOT IN " +
           "(SELECT e.courseRun.id FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId)")
    List<CourseRun> findRunsUserNotEnrolledIn(@Param("user") User user, @Param("courseId") Long courseId);
}
