package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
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
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Eagerly loads course and instructor for the course-run list (instructor is
    // displayed there and open-in-view is off).
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.course = :course")
    List<CourseRun> findByCourseWithInstructor(@Param("course") Course course);

    // Active runs the signed-in user is the assigned instructor of — the direct
    // menu entries into each run's overview.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course AND r.instructor.id = :instructorId AND r.status = 'active' " +
           "ORDER BY r.startDate")
    List<CourseRun> findActiveRunsByCourseAndInstructor(@Param("course") Course course,
                                                        @Param("instructorId") Long instructorId);
}
