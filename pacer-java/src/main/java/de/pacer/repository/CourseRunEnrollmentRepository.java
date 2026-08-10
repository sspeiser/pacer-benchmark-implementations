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

    // Staff-role users never contribute to any progression figure (see the
    // multi-run spec): the course-run list's Enrolled count excludes them.
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :courseRun AND e.user.isStaff = false")
    long countByCourseRunExcludingStaff(@Param("courseRun") CourseRun courseRun);

    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);

    // Eagerly loads user so the schedule page can render names without open-in-view.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :courseRun ORDER BY e.sequence")
    List<CourseRunEnrollment> findByCourseRunWithUsers(@Param("courseRun") CourseRun courseRun);

    // Eagerly loads user (and course run) so remove/rename flows can read them without open-in-view.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user JOIN FETCH e.courseRun WHERE e.id = :id")
    Optional<CourseRunEnrollment> findWithUserById(@Param("id") Long id);
}
