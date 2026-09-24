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

    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :courseRun ORDER BY e.user.lastName, e.user.firstName")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("courseRun") CourseRun courseRun);

    /**
     * Check if a user is enrolled in a specific course run.
     */
    boolean existsByUserAndCourseRun(User user, CourseRun courseRun);

    /**
     * Find enrollment by ID with user eagerly loaded.
     */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.id = :id")
    Optional<CourseRunEnrollment> findWithUserById(@Param("id") Long id);
}
