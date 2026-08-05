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

    // Count how many course runs a user is enrolled in for a given course (for "Course runs" column)
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId")
    long countByUserAndCourseId(@Param("userId") Long userId, @Param("courseId") Long courseId);

    // Find runs a user is enrolled in that are NOT demo and NOT already enrolled (for move target options)
    @Query("SELECT r FROM CourseRun r WHERE r.course.id = :courseId AND r.status != 'demo' " +
           "AND r.id NOT IN (SELECT e.courseRun.id FROM CourseRunEnrollment e WHERE e.user.id = :userId)")
    List<CourseRun> findNonDemoRunsNotEnrolledByUser(@Param("courseId") Long courseId, @Param("userId") Long userId);

    // Find all runs a user is enrolled in for a course (with run details loaded)
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId ORDER BY e.sequence")
    List<CourseRunEnrollment> findByUserIdAndCourseIdWithRuns(@Param("userId") Long userId, @Param("courseId") Long courseId);
}
