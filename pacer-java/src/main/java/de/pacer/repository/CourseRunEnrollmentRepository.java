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

    /** Like findByCourseRun but eagerly loads the user to avoid lazy-init outside transaction. */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun run);

    /** Count non-demo, non-staff enrollments in a course run (for Enrolled column on course-run list). */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.user u WHERE e.courseRun = :run AND e.courseRun.status != 'demo' AND u.isStaff = false")
    long countNonDemoByCourseRun(@Param("run") CourseRun run);

    /** Non-demo enrollments for a course run, eagerly loading user (for run overview participant list). */
    @Query("SELECT DISTINCT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run AND e.courseRun.status != 'demo'")
    List<CourseRunEnrollment> findNonDemoByCourseRunWithUser(@Param("run") CourseRun run);

    /** All runs a user is enrolled in for a given course (for move-destination filtering). */
    @Query("SELECT DISTINCT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    List<CourseRunEnrollment> findByUserAndCourseIdWithRuns(@Param("user") User user, @Param("courseId") Long courseId);

    /** Count non-demo enrollments for a user across a course (for Course runs column). */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    long countNonDemoByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);
}
