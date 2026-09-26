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

    // Find all runs for a course - sorted in Java
    @Query("SELECT DISTINCT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course")
    List<CourseRun> findByCourseWithInstructor(@Param("course") Course course);

    // Find runs filtered by status - sorted in Java
    @Query("SELECT DISTINCT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course AND LOWER(r.status) = LOWER(:status)")
    List<CourseRun> findByCourseAndStatus(@Param("course") Course course, 
                                          @Param("status") String status);

    // Find runs for a course with assigned instructor - sorted in Java
    @Query("SELECT DISTINCT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course AND r.instructor.id = :instructorId")
    List<CourseRun> findByCourseAndInstructor(@Param("course") Course course, 
                                              @Param("instructorId") Long instructorId);

    // Find runs for a course with assigned instructor and status filter - sorted in Java
    @Query("SELECT DISTINCT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course AND r.instructor.id = :instructorId AND LOWER(r.status) = LOWER(:status)")
    List<CourseRun> findByCourseAndInstructorAndStatus(
            @Param("course") Course course, 
            @Param("instructorId") Long instructorId,
            @Param("status") String status);
}
