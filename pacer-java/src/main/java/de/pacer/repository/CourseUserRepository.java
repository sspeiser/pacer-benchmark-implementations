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

    @Query(value = "SELECT DISTINCT cu FROM CourseUser cu JOIN FETCH cu.user " +
                   "WHERE cu.course = :course AND cu.isParticipant = true " +
                   "AND NOT EXISTS (SELECT 1 FROM CourseRunEnrollment cre WHERE cre.user = cu.user AND cre.courseRun = :run)")
    List<CourseUser> findParticipantsNotEnrolledInRun(@Param("course") Course course, @Param("run") CourseRun run);

    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user LEFT JOIN FETCH cu.course WHERE cu.id = :id")
    Optional<CourseUser> findWithUserAndCourseById(@Param("id") Long id);
}
