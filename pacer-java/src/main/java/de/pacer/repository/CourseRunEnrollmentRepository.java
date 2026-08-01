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

    /** Get all enrollments for a specific run (scoped to that run's participants). */
    @Query("SELECT e FROM CourseRunEnrollment e LEFT JOIN FETCH e.user WHERE e.courseRun.id = :runId")
    List<CourseRunEnrollment> findByCourseRunWithUsers(@Param("runId") Long runId);



    long countByCourseRun(CourseRun courseRun);

    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);
}
