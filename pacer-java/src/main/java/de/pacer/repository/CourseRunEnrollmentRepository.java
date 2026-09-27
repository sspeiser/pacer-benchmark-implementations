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

    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e " +
           "JOIN FETCH e.user u WHERE e.courseRun = :run AND NOT u.isStaff " +
           "AND e.courseRun.status != 'demo'")
    long countNonDemoByCourseRun(@Param("run") CourseRun run);

    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);

    // Eagerly loads the (otherwise LAZY) user so callers can render its details
    // without open-in-view.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun run);

    // Counts how many non-demo runs a user is enrolled in for this course.
    @Query("SELECT COUNT(DISTINCT e.courseRun.id) FROM CourseRunEnrollment e " +
           "WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId " +
           "AND e.courseRun.status != 'demo'")
    long countNonDemoRunsByUserAndCourse(@Param("userId") Long userId, @Param("courseId") Long courseId);

    // Get all non-demo course runs for a given course.
    @Query("SELECT DISTINCT r FROM CourseRun r WHERE r.course.id = :courseId AND r.status != 'demo'")
    List<CourseRun> findNonDemoRunsByCourse(@Param("courseId") Long courseId);

    // Get all runs the user is currently enrolled in for this course.
    @Query("SELECT e.courseRun FROM CourseRunEnrollment e WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId")
    List<CourseRun> findRunsForUserAndCourse(@Param("userId") Long userId, @Param("courseId") Long courseId);
}
