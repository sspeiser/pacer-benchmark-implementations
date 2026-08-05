package de.pacer.repository;

import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseRunEnrollment;
import de.pacer.domain.CourseUser;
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

    // Eagerly loads user so callers can access reg.getUser().email without open-in-view
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :courseRun")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("courseRun") CourseRun courseRun);

    // Eagerly loads user so callers can access reg.getUser().email without open-in-view
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun.id = :courseRunId ORDER BY e.user.lastName, e.user.firstName")
    List<CourseRunEnrollment> findByCourseRunIdRunWithUser(@Param("courseRunId") Long courseRunId);

    // Find users who are NOT already enrolled in this run (for the enroll select)
    @Query("SELECT cu FROM CourseUser cu WHERE cu.course = :course AND cu.isParticipant = true " +
           "AND cu.user.id NOT IN (SELECT e.user.id FROM CourseRunEnrollment e WHERE e.courseRun = :run)")
    List<CourseUser> findAvailableParticipantsForRun(@Param("course") de.pacer.domain.Course course, @Param("run") CourseRun run);

    boolean existsByUserIdAndCourseRunId(Long userId, Long courseRunId);
}
