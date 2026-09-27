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

    /**
     * Count enrollments for this run, excluding staff users and demo runs.
     */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :courseRun AND e.user.isStaff = false AND e.courseRun.status != 'demo'")
    long countActiveNonStaffByCourseRun(@Param("courseRun") CourseRun courseRun);

    /**
     * Count distinct runs a user is enrolled in for a given course, excluding demo runs.
     */
    @Query("SELECT COUNT(DISTINCT e.courseRun.id) FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    long countDistinctNonDemoRunsForUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Get all runs a user is enrolled in for a course (their IDs only, excluding demo).
     */
    @Query("SELECT DISTINCT e.courseRun.id FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    List<Long> findNonDemoCourseRunIdsForUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);
}
