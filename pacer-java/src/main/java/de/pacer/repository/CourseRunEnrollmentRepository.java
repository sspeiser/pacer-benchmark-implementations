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

    /** Returns CourseUsers (with user eagerly loaded) for participants enrolled in the given run. */
    @Query("SELECT DISTINCT cu FROM CourseUser cu " +
           "JOIN CourseRunEnrollment cre ON cre.user.id = cu.user.id " +
           "WHERE cre.courseRun.id = :runId AND cu.course.id = :courseId AND cu.isParticipant = true " +
           "ORDER BY cu.user.lastName, cu.user.firstName")
    List<CourseUser> findEnrolledCourseUsersByRun(@Param("runId") Long runId, @Param("courseId") Long courseId);
}
