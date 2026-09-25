package de.pacer.repository;

import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseRunEnrollment;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;
import java.util.Set;

public interface CourseRunEnrollmentRepository extends JpaRepository<CourseRunEnrollment, Long> {
    Optional<CourseRunEnrollment> findByUserAndCourseRun(User user, CourseRun courseRun);

    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    List<CourseRunEnrollment> findByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    long countByCourseRun(CourseRun courseRun);

    /** Count non-staff enrollments for a run (staff users never appear on overview) */
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :run AND e.user.isStaff = false")
    long countNonStaffByCourseRun(@Param("run") CourseRun courseRun);

    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);

    // Eagerly loads the (otherwise LAZY) user so callers can render its details
    // without open-in-view.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun run);

    /**
     * Returns the set of course run IDs that a user is enrolled in for a course,
     * excluding demo runs. Used to compute "course runs" count and filter out demo
     * enrollments from progression figures.
     */
    @Query("SELECT e.courseRun.id FROM CourseRunEnrollment e " +
           "WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId " +
           "AND e.courseRun.status <> 'demo'")
    Set<Long> findNonDemoCourseRunIdsByUserAndCourse(
            @Param("userId") Long userId, @Param("courseId") Long courseId);

    /** Count non-demo enrollments for a user in a course */
    @Query("SELECT COUNT(DISTINCT e.courseRun.id) FROM CourseRunEnrollment e " +
           "WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId " +
           "AND e.courseRun.status <> 'demo'")
    long countNonDemoCourseRunsByUserAndCourse(
            @Param("userId") Long userId, @Param("courseId") Long courseId);

    /** Check if user is enrolled in any non-demo run of a course */
    @Query("SELECT COUNT(e) > 0 FROM CourseRunEnrollment e " +
           "WHERE e.user.id = :userId AND e.courseRun.course.id = :courseId " +
           "AND e.courseRun.status <> 'demo'")
    boolean existsNonDemoEnrollmentByUserAndCourse(
            @Param("userId") Long userId, @Param("courseId") Long courseId);
}
