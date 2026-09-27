package de.pacer.repository;

import de.pacer.domain.Course;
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

    /**
     * Requirement 1: Total enrollment count across all active + demo runs for this course.
     */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e " +
           "WHERE e.courseRun.course = :course AND e.courseRun.status IN :statuses")
    long sumByCourseAndStatusIn(@Param("course") Course course, @Param("statuses") Collection<String> statuses);

    /**
     * Requirement 2: Count enrollments for a participant across all runs of this course.
     */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e " +
           "WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    long countByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /**
     * Finds enrollment with both User and CourseRun eagerly loaded.
     */
    @Query("SELECT e FROM CourseRunEnrollment e " +
           "JOIN FETCH e.user JOIN FETCH e.courseRun WHERE e.id = :id")
    Optional<CourseRunEnrollment> findByIdWithUserAndRun(@Param("id") Long id);
}
