package de.pacer.repository;

import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseRunEnrollment;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.Collection;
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

    // Find all enrollments for a user in a given course, with the course run loaded.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId")
    List<CourseRunEnrollment> findByUserIdAndCourseId(@Param("userId") Long userId, @Param("courseId") Long courseId);

    // Count non-demo enrollments for a user in a course (used for "Course runs" column).
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId AND COALESCE(e.courseRun.status, 'active') <> 'demo'")
    long countNonDemoByUserIdAndCourseId(@Param("userId") Long userId, @Param("courseId") Long courseId);

    // Find distinct course run ids that a user is enrolled in for a given course.
    @Query("SELECT DISTINCT e.courseRun.id FROM CourseRunEnrollment e WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId")
    List<Long> findDistinctCourseRunIdsByUserIdAndCourseId(@Param("userId") Long userId, @Param("courseId") Long courseId);
}
