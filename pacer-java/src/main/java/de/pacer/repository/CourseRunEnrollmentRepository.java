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

    // Count non-demo run enrollments for a user in a given course — used for the "Course runs" column.
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status != 'demo'")
    long countNonDemoEnrollmentsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    // Get all course run IDs a user is enrolled in for a given course — used to exclude them from move targets.
    @Query("SELECT e.courseRun.id FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    List<Long> findCourseRunIdsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    // Count enrollments for a run excluding staff users — used for "Enrolled" count on course-run list.
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :courseRun AND e.user.isStaff = false")
    long countNonStaffByCourseRun(@Param("courseRun") CourseRun courseRun);
}
