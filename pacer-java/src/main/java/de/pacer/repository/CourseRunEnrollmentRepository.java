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

    /**
     * Find enrollments for a course run, eagerly loading the user.
     */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :courseRun ORDER BY e.user.lastName, e.user.firstName")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("courseRun") CourseRun courseRun);

    /**
     * Find course participant IDs who are NOT enrolled in this specific run.
     */
    @Query("SELECT cu.id FROM CourseUser cu WHERE cu.course.id = :courseId AND cu.isParticipant = true AND cu.id NOT IN " +
           "(SELECT e.user.id FROM CourseRunEnrollment e WHERE e.courseRun.id = :courseRunId)")
    List<Long> findParticipantIdsNotInRun(@Param("courseId") Long courseId, @Param("courseRunId") Long courseRunId);
}
