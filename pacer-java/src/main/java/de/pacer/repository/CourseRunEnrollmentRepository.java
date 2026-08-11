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

    /** Enrollments which are allowed to contribute to progression figures. */
    @Query("SELECT count(e) FROM CourseRunEnrollment e WHERE e.courseRun = :courseRun " +
           "AND e.user.isStaff = false AND lower(coalesce(e.courseRun.status, 'active')) <> 'demo'")
    long countProgressionEnrollmentsByCourseRun(@Param("courseRun") CourseRun courseRun);

    @Query("SELECT count(e) FROM CourseRunEnrollment e WHERE e.user = :user " +
           "AND e.courseRun.course.id = :courseId AND lower(coalesce(e.courseRun.status, 'active')) <> 'demo'")
    long countProgressionRunsByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :courseRun ORDER BY e.user.username")
    List<CourseRunEnrollment> findByCourseRun(@Param("courseRun") CourseRun courseRun);
}
