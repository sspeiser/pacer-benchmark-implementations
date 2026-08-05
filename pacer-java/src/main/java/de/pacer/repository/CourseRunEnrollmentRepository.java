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

    /** Count non-demo enrollments for a user within a course (for the "Course runs" column). */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    long countNonDemoByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Find all runs of a course that the user is NOT enrolled in. */
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course.id = :courseId AND r.id NOT IN (SELECT e.courseRun.id FROM CourseRunEnrollment e WHERE e.user = :user)")
    List<CourseRun> findCourseRunsNotEnrolled(@Param("courseId") Long courseId, @Param("user") User user);

    /** Count enrollments for a run excluding staff users. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.user u WHERE e.courseRun = :run AND NOT u.isStaff")
    long countByCourseRunWithUserIsStaffFalse(@Param("run") CourseRun courseRun);

    /** All non-demo runs of the course, ordered by start date. */
    @Query("SELECT r FROM CourseRun r WHERE r.course.id = :courseId AND r.status != 'demo' ORDER BY r.startDate")
    List<CourseRun> findNonDemoByCourseId(@Param("courseId") Long courseId);

    /** Find all enrollments of a user in non-demo runs of the course, with run+user fetched. */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user JOIN FETCH e.courseRun WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    List<CourseRunEnrollment> findNonDemoEnrollmentsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);
}
