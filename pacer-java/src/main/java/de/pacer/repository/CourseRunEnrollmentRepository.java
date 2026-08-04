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

    /** Enrollments in a course run, excluding demo runs and staff users. */
    @Query("SELECT DISTINCT e FROM CourseRunEnrollment e JOIN FETCH e.user " +
            "JOIN FETCH e.courseRun cr " +
            "WHERE e.courseRun = :run AND cr.status <> 'demo'")
    List<CourseRunEnrollment> findNonDemoEnrollmentsByCourseRun(@Param("run") CourseRun run);

    /** Count non-staff, non-demo enrollments in a course run. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e JOIN e.user u " +
            "JOIN e.courseRun cr " +
            "WHERE e.courseRun = :run AND cr.status <> 'demo' AND u.isStaff = false")
    long countNonStaffNonDemoByCourseRun(@Param("run") CourseRun run);

    /** Count non-demo runs a user is enrolled in (for the Course runs column). */
    @Query("SELECT COUNT(DISTINCT e.courseRun) FROM CourseRunEnrollment e " +
            "JOIN e.courseRun cr " +
            "WHERE e.user = :user AND cr.status <> 'demo'")
    long countNonDemoRunsByUser(@Param("user") User user);

    /** Non-demo course runs that the given user is NOT enrolled in (for move destinations). */
    @Query("SELECT DISTINCT r FROM CourseRun r " +
            "JOIN r.course c " +
            "WHERE c = :course AND r.status <> 'demo' " +
            "AND r.id <> :excludeRunId " +
            "AND NOT EXISTS (SELECT 1 FROM CourseRunEnrollment e2 " +
            "WHERE e2.user = :user AND e2.courseRun.id = r.id)")
    List<CourseRun> findNonDemoRunsNotEnrolled(@Param("course") de.pacer.domain.Course course,
                                                @Param("user") User user,
                                                @Param("excludeRunId") Long excludeRunId);

    /** All enrollments for a user in a given course's runs. */
    @Query("SELECT DISTINCT e FROM CourseRunEnrollment e " +
            "JOIN e.courseRun cr JOIN cr.course c " +
            "WHERE e.user = :user AND c = :course")
    List<CourseRunEnrollment> findByUserAndCourse(@Param("user") User user, @Param("course") de.pacer.domain.Course course);
}
