package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface CourseRunRepository extends JpaRepository<CourseRun, Long> {
    List<CourseRun> findByCourseOrderByStartDate(Course course);
    List<CourseRun> findByCourseAndEnrollmentOpenTrue(Course course);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Eagerly loads course AND instructor for edit form (open-in-view=false safe)
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.course LEFT JOIN FETCH r.instructorUser WHERE r.id = :id")
    Optional<CourseRun> findWithCourseAndInstructorById(@Param("id") Long id);

    // Find all runs of a course with course and instructor eagerly loaded (for list view)
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructorUser WHERE r.course = :course")
    List<CourseRun> findByCourseWithInstructor(@Param("course") Course course);

    // Find instructor candidates: staff users + course instructors
    @Query("SELECT u FROM CourseUser cu JOIN cu.user u WHERE cu.course.id = :courseId AND cu.isInstructor = true")
    List<User> findInstructorUsersByCourse(@Param("courseId") Long courseId);
}
