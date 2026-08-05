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

    // Count enrollments for a user in non-demo runs of a given course (Requirement 6)
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    long countNonDemoByCourseIdForUser(@Param("courseId") Long courseId, @Param("userId") Long userId);

    // Count non-staff enrollments for a course run (Requirement 6: exclude staff from Enrolled total)
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.user WHERE e.courseRun.id = :runId AND e.user.isStaff = false")
    long countNonStaffByCourseRun(@Param("runId") Long runId);
}
