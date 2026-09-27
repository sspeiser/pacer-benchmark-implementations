package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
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

    // Find course participants who are NOT enrolled in the given run.
    // Used for the enrollment select on a run's enrollments page.
    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user " +
           "WHERE cu.course = :course AND cu.isParticipant = true " +
           "AND NOT EXISTS (SELECT e FROM CourseRunEnrollment e WHERE e.user.id = cu.user.id AND e.courseRun = :run)")
    List<CourseUser> findParticipantsNotInRun(@Param("course") Course course, @Param("run") CourseRun run);
}
