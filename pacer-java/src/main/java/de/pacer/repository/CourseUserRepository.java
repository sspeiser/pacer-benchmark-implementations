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

    /** Like findByUserAndCourse but eagerly loads the user. */
    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.user = :user AND cu.course = :course")
    Optional<CourseUser> findWithUserByUserAndCourse(@Param("user") User user, @Param("course") Course course);

    List<CourseUser> findByCourse(Course course);

    List<CourseUser> findByCourseAndIsParticipantTrue(Course course);

    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.course = :course AND cu.isParticipant = true ORDER BY cu.user.lastName, cu.user.firstName")
    List<CourseUser> findParticipantsByCourse(@Param("course") Course course);

    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.course = :course AND cu.isInstructor = true")
    List<CourseUser> findInstructorsByCourse(@Param("course") Course course);

    /** Participants of the course who are NOT enrolled in the given course run. */
    @Query("SELECT DISTINCT cu FROM CourseUser cu JOIN FETCH cu.user " +
            "WHERE cu.course = :course AND cu.isParticipant = true " +
            "AND NOT EXISTS (SELECT 1 FROM CourseRunEnrollment cre " +
            "WHERE cre.user = cu.user AND cre.courseRun.id = :runId)")
    List<CourseUser> findParticipantsNotInRun(@Param("course") Course course, @Param("runId") Long runId);

    /** Non-staff participants of the course. */
    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user " +
            "WHERE cu.course = :course AND cu.isParticipant = true AND cu.user.isStaff = false " +
            "ORDER BY cu.user.lastName, cu.user.firstName")
    List<CourseUser> findNonStaffParticipantsByCourse(@Param("course") Course course);

    /** Find a participant's CourseUser record, excluding staff. */
    @Query("SELECT DISTINCT cu FROM CourseUser cu JOIN FETCH cu.user " +
            "WHERE cu.user = :user AND cu.course = :course AND cu.isParticipant = true AND cu.user.isStaff = false")
    Optional<CourseUser> findNonStaffParticipantByUserAndCourse(@Param("user") User user, @Param("course") Course course);
}
