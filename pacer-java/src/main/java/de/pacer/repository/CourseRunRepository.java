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
    List<CourseRun> findByCourse(Course course);
    
    // Sorted: semester DESC (nulls last), study_program ASC (nulls last), course_level ASC (nulls last)
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.course = :course ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, " +
           "CASE WHEN r.studyProgram IS NULL THEN 1 ELSE 0 END, r.studyProgram ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN 1 ELSE 0 END, r.courseLevel ASC")
    List<CourseRun> findByCourseWithIdentityOrder(@Param("course") Course course);

    // Filtered by status
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.course = :course AND LOWER(r.status) = LOWER(:status)")
    List<CourseRun> findByCourseAndStatus(@Param("course") Course course, @Param("status") String status);

    // Filtered by status and sorted like above
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.course = :course AND LOWER(r.status) = LOWER(:status) ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, " +
           "CASE WHEN r.studyProgram IS NULL THEN 1 ELSE 0 END, r.studyProgram ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN 1 ELSE 0 END, r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusWithIdentityOrder(@Param("course") Course course, @Param("status") String status);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);
}
