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

    /** Count enrollments for a run, excluding staff users and demo runs. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e " +
           "WHERE e.courseRun = :run AND e.user.isStaff = false")
    long countNonStaffByCourseRun(@Param("run") CourseRun run);

    /** Check whether a user is enrolled in a specific course run. */
    boolean existsByUserAndCourseRun(User user, CourseRun courseRun);

    /** Find all course run IDs for a given user in a course. */
    @Query("SELECT DISTINCT e.courseRun.id FROM CourseRunEnrollment e " +
           "WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    List<Long> findCourseRunIdsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Count non-demo enrollments for a user in a course. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e " +
           "WHERE e.user = :user AND e.courseRun.course.id = :courseId " +
           "AND (e.courseRun.status IS NULL OR NOT e.courseRun.status = 'demo')")
    long countNonDemoByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);
}
