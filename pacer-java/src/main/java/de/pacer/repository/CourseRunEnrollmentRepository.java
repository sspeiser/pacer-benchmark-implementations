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

    // Eagerly loads user so the schedule page can render names without open-in-view.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :courseRun ORDER BY e.sequence")
    List<CourseRunEnrollment> findByCourseRunWithUsers(@Param("courseRun") CourseRun courseRun);

    // Eagerly loads courseRun and user so remove-from-run can check the run and
    // render the message without open-in-view; both are otherwise LAZY.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun JOIN FETCH e.user WHERE e.id = :id")
    Optional<CourseRunEnrollment> findByIdWithCourseRunAndUser(@Param("id") Long id);
}
