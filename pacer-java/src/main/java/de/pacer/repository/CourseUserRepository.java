package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseUser;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface CourseUserRepository extends JpaRepository<CourseUser, Long> {
    Optional<CourseUser> findByUserAndCourse(User user, Course course);

    List<CourseUser> findByCourse(Course course);

    List<CourseUser> findByCourseAndIsParticipantTrue(Course course);

    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.course = :course AND cu.isParticipant = true ORDER BY cu.user.lastName, cu.user.firstName")
    List<CourseUser> findParticipantsByCourse(@Param("course") Course course);

    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.course = :course AND cu.isInstructor = true")
    List<CourseUser> findInstructorsByCourse(@Param("course") Course course);

    /**
     * Find all user ids who are instructors of a course.
     */
    @Query("SELECT cu.user.id FROM CourseUser cu WHERE cu.course = :course AND cu.isInstructor = true")
    List<Long> findInstructorUserIdsByCourse(@Param("course") Course course);

    /**
     * Find course participants not yet enrolled in a specific course run.
     * Uses a subquery to exclude users who already have a CourseRunEnrollment for the given run.
     */
    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.course = :course AND cu.isParticipant = true " +
           "AND NOT EXISTS (SELECT 1 FROM CourseRunEnrollment cre WHERE cre.user = cu.user AND cre.courseRun.id = :runId) " +
           "ORDER BY cu.user.lastName, cu.user.firstName")
    List<CourseUser> findParticipantsNotInRun(@Param("course") Course course, @Param("runId") Long runId);

    /**
     * Find CourseUsers by user IDs, eagerly loading their user association.
     */
    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.user.id IN :userIds AND cu.course = :course")
    List<CourseUser> findByUserIdsAndCourse(@Param("userIds") List<Long> userIds, @Param("course") Course course);
}
