package de.pacer.repository;

import de.pacer.domain.Course;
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

    /** All users enrolled in a specific run. */
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run ORDER BY e.sequence")
    List<CourseRunEnrollment> findWithUserByCourseRun(@Param("run") CourseRun courseRun);

    /** Users who are CourseUsers for the course but NOT enrolled in this specific run. */
    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user " +
            "WHERE cu.course = :course AND cu.isParticipant = true " +
            "AND cu.user.id NOT IN (SELECT e.user.id FROM CourseRunEnrollment e WHERE e.courseRun = :run)")
    List<CourseUser> findByCourseToNonEnrolledInCourseUsers(@Param("course") Course course, @Param("run") CourseRun run);
}
