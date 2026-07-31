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

    /** All enrollments for a user across all course runs of a given course (non-Demo only). */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.user = :user "
            + "AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    List<CourseRunEnrollment> findByUserAndCourseIdNonDemo(@Param("user") User user,
                                                            @Param("courseId") Long courseId);

    /** All enrollments for users in a given set of course runs, eager-loading user + run. */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user JOIN FETCH e.courseRun "
            + "WHERE e.courseRun IN :runs")
    List<CourseRunEnrollment> findByCourseRunWithUserAndRuns(@Param("runs") List<CourseRun> runs);
}
