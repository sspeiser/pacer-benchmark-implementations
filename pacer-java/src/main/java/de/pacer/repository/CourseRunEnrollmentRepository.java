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

    /** Count enrollments for a user in non-demo runs of the given course. */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e " +
            "JOIN e.courseRun r WHERE e.user = :user AND r.course.id = :courseId AND r.status != 'demo'")
    long countNonDemoByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    /** Count non-staff enrollments for a course run (excludes users with is_staff=true). */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e " +
            "JOIN e.user u WHERE e.courseRun = :run AND u.isStaff = false")
    long countNonStaffByCourseRun(@Param("run") CourseRun run);
}
