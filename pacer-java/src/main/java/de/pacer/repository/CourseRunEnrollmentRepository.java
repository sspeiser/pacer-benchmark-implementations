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

    // The course-run list's "Enrolled" count: staff-role users are excluded from
    // every count shown on a run's overview (R12/R6).
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :courseRun AND e.user.isStaff = false")
    long countByCourseRunExcludingStaff(@Param("courseRun") CourseRun courseRun);

    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);

    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :courseRun")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("courseRun") CourseRun courseRun);

    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user JOIN FETCH e.courseRun WHERE e.id = :id")
    Optional<CourseRunEnrollment> findByIdWithUserAndCourseRun(@Param("id") Long id);
}
