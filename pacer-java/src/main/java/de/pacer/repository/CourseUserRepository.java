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

    // Eagerly loads the user so callers can read username/email without open-in-view.
    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.id = :id")
    Optional<CourseUser> findWithUserById(@Param("id") Long id);

    List<CourseUser> findByCourse(Course course);

    List<CourseUser> findByCourseAndIsParticipantTrue(Course course);

    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.course = :course AND cu.isParticipant = true ORDER BY cu.user.lastName, cu.user.firstName")
    List<CourseUser> findParticipantsByCourse(@Param("course") Course course);

    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.course = :course AND cu.isInstructor = true")
    List<CourseUser> findInstructorsByCourse(@Param("course") Course course);

    // Exactly the participants enrolled in a given run (R2) — driven by CourseRunEnrollment,
    // not by CourseUser.isParticipant, so a staff-role user enrolled in the run still appears here.
    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user u WHERE cu.course = :course AND u.id IN " +
           "(SELECT e.user.id FROM CourseRunEnrollment e WHERE e.courseRun = :run) " +
           "ORDER BY u.lastName, u.firstName")
    List<CourseUser> findByCourseAndEnrolledInRun(@Param("course") Course course, @Param("run") CourseRun run);
}
