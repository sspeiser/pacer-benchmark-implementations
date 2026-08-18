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

    // Eagerly loads the assigned instructor so templates can read it with open-in-view off.
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course")
    List<CourseRun> findByCourseWithInstructor(@Param("course") Course course);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithInstructorById(@Param("id") Long id);

    // Eagerly loads both course and instructor for the run overview page.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithCourseAndInstructorById(@Param("id") Long id);

    // Active runs the user is the assigned instructor of (for the course menu).
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.instructor = :instructor AND r.status = 'active' ORDER BY r.startDate")
    List<CourseRun> findActiveRunsByInstructor(@Param("instructor") User instructor);
}
