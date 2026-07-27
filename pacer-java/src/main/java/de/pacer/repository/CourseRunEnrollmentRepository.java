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

    /** Count enrollments for a user across all runs of a course. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId")
    long countByUserIdAndCourseId(@Param("userId") Long userId, @Param("courseId") Long courseId);

    /** Find all distinct course-run IDs a user is enrolled in for a given course. */
    @Query("SELECT DISTINCT e.courseRun.id FROM CourseRunEnrollment e WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId")
    List<Long> findCourseRunIdsByUserIdAndCourseId(@Param("userId") Long userId, @Param("courseId") Long courseId);

    /** Count enrollments for a run excluding staff users and demo runs. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.user u JOIN e.courseRun r " +
           "WHERE e.courseRun = :run AND u.isStaff = false AND r.status != 'demo'")
    long countByCourseRunExcludingStaffAndDemo(@Param("run") CourseRun run);
}
