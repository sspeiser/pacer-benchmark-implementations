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

    /** Returns the number of course runs (for one course) that a user is enrolled in. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    long countByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** All course runs for a given course (for the "Move to another run" candidate list). */
    @Query("SELECT r FROM CourseRun r WHERE r.course.id = :courseId ORDER BY r.startDate DESC")
    List<CourseRun> findByCourseIdOrderByStartDateDesc(@Param("courseId") Long courseId);

    /** Count of non-demo enrollments in a given course for each participant. */
    @Query("SELECT e.user.id as userId, COUNT(e) as cnt " +
           "FROM CourseRunEnrollment e WHERE e.courseRun.course.id = :courseId " +
           "AND e.courseRun.status != 'demo' GROUP BY e.user.id")
    List<Object[]> countNonDemoByUser(@Param("courseId") Long courseId);

    /** Count of non-staff-user enrollments in a given run. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :run AND e.user.isStaff = false")
    long countNonStaffByCourseRun(@Param("run") CourseRun run);
}
