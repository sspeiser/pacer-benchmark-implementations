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

    // Excludes staff-role users, who never contribute to a course run's progression figures.
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :run AND e.user.isStaff = false")
    long countByCourseRunExcludingStaff(@Param("run") CourseRun run);

    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);

    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun run);

    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.id = :id")
    Optional<CourseRunEnrollment> findByIdWithUser(@Param("id") Long id);
}
