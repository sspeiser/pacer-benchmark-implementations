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

    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.courseRun.course.id = :courseId")
    List<CourseRunEnrollment> findByCourseId(@Param("courseId") Long courseId);

    long countByCourseRun(CourseRun courseRun);

    /**
     * Enrollments that count toward progression figures: the enrolled user must
     * not have the staff role, and the enrollment must not be in a Demo run.
     * A Demo run's own count is therefore always 0.
     */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :courseRun AND e.user.isStaff = false AND e.courseRun.status <> 'demo'")
    long countVisibleByCourseRun(@Param("courseRun") CourseRun courseRun);

    /**
     * Per-user count of enrollments in non-Demo runs of a course, keyed by user id.
     * Used for the overview's "Course runs" column.
     */
    @Query("SELECT e.user.id, COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun.course.id = :courseId AND e.courseRun.status <> 'demo' GROUP BY e.user.id")
    List<Object[]> countVisibleByUserAndCourseId(@Param("courseId") Long courseId);

    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);

    // Eagerly loads user so the schedule page can render names without open-in-view.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :courseRun ORDER BY e.sequence")
    List<CourseRunEnrollment> findByCourseRunWithUsers(@Param("courseRun") CourseRun courseRun);

    // Eagerly loads user (and course run) so remove/rename flows can read them without open-in-view.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user JOIN FETCH e.courseRun WHERE e.id = :id")
    Optional<CourseRunEnrollment> findWithUserById(@Param("id") Long id);
}
