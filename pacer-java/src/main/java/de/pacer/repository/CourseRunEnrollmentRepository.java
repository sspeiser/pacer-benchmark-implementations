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

    // Same as above but eagerly loads User so it's accessible outside the transaction.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run ORDER BY e.sequence")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun courseRun);

    // Eagerly loads User and CourseRun, excluding demo runs.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user JOIN FETCH e.courseRun " +
           "WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    List<CourseRunEnrollment> findByUserAndCourseIdExcludingDemo(@Param("user") User user, @Param("courseId") Long courseId);

    // Count enrollments for a run, excluding staff users.
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.user u WHERE e.courseRun = :run AND u.isStaff = false")
    long countByCourseRunExcludingStaff(@Param("run") CourseRun courseRun);

    // Count enrollments for a run, excluding both staff users and demo-run enrollments.
    // (If the run itself is demo, this returns 0; otherwise it returns non-staff count.)
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.user u WHERE e.courseRun = :run " +
           "AND u.isStaff = false AND e.courseRun.status != 'demo'")
    long countByCourseRunExcludingStaffAndDemo(@Param("run") CourseRun courseRun);

    // All enrollments for a user in a course, eagerly loading the course run.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user JOIN FETCH e.courseRun " +
           "WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    List<CourseRunEnrollment> findByUserAndCourseIdWithRuns(@Param("user") User user, @Param("courseId") Long courseId);

    // Find all distinct course run IDs a user is enrolled in (excluding demo).
    @Query("SELECT DISTINCT e.courseRun FROM CourseRunEnrollment e " +
           "WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    List<CourseRun> findDistinctRunsExcludingDemo(@Param("user") User user, @Param("courseId") Long courseId);

    // Find all course run IDs a user is enrolled in (including demo) — to build the exclusion set for move.
    @Query("SELECT e.courseRun.id FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    List<Long> findEnrolledRunIds(@Param("user") User user, @Param("courseId") Long courseId);
}
