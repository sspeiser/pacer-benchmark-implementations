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
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Find all runs of a course, sorted by semester DESC (nulls last), then study program ASC, then course level ASC.
    @Query("SELECT DISTINCT r FROM CourseRun r " +
           "JOIN FETCH r.course " +
           "LEFT JOIN FETCH r.assignedInstructor " +
           "WHERE r.course.id = :courseId")
    List<CourseRun> findByCourseIdSorted(@Param("courseId") Long courseId);

    // Filter by status
    @Query("SELECT DISTINCT r FROM CourseRun r " +
           "JOIN FETCH r.course " +
           "LEFT JOIN FETCH r.assignedInstructor " +
           "WHERE r.course.id = :courseId AND r.status = :status")
    List<CourseRun> findByCourseIdAndStatusSorted(@Param("courseId") Long courseId, @Param("status") String status);

    // Filter by assigned instructor (for "my runs" scope)
    @Query("SELECT DISTINCT r FROM CourseRun r " +
           "JOIN FETCH r.course " +
           "LEFT JOIN FETCH r.assignedInstructor " +
           "WHERE r.course.id = :courseId AND r.assignedInstructor.id = :instructorId")
    List<CourseRun> findByCourseIdAndInstructorSorted(@Param("courseId") Long courseId, @Param("instructorId") Long instructorId);

    // Filter by status AND assigned instructor
    @Query("SELECT DISTINCT r FROM CourseRun r " +
           "JOIN FETCH r.course " +
           "LEFT JOIN FETCH r.assignedInstructor " +
           "WHERE r.course.id = :courseId AND r.status = :status AND r.assignedInstructor.id = :instructorId")
    List<CourseRun> findByCourseIdAndStatusAndInstructorSorted(@Param("courseId") Long courseId, @Param("status") String status, @Param("instructorId") Long instructorId);
}
