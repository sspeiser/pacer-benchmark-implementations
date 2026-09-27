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

    // Eagerly loads user so the overview/template can render without open-in-view
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun courseRun);

    // Counts enrollments in non-demo runs only (for Enrolled count on course-run list)
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :run AND e.courseRun.status != 'demo'")
    long countNonDemoEnrollmentsByCourseRun(@Param("run") CourseRun courseRun);

    // Checks if a user has any enrollment in non-demo runs for a given course
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    long countNonDemoEnrollmentsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    // Counts enrollments in a run excluding staff users (for Enrolled count on course-run list)
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :run AND NOT e.user.isStaff")
    long countNonStaffEnrollmentsByCourseRun(@Param("run") CourseRun courseRun);
}
