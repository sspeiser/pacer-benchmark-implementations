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
    
    // Find all runs for a course with proper ordering: semester desc, studyProgram asc, courseLevel asc
    // Runs with null/unset semester sort last
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course ORDER BY " +
           "CASE WHEN r.semester IS NULL OR r.semester = '' THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "CASE WHEN r.studyProgram IS NULL OR r.studyProgram = '' THEN 1 ELSE 0 END, " +
           "r.studyProgram ASC, " +
           "CASE WHEN r.courseLevel IS NULL OR r.courseLevel = '' THEN 1 ELSE 0 END, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseWithSortOrder(@Param("course") Course course);

    // Filter by status
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND LOWER(r.status) = LOWER(:status) ORDER BY " +
           "CASE WHEN r.semester IS NULL OR r.semester = '' THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "CASE WHEN r.studyProgram IS NULL OR r.studyProgram = '' THEN 1 ELSE 0 END, " +
           "r.studyProgram ASC, " +
           "CASE WHEN r.courseLevel IS NULL OR r.courseLevel = '' THEN 1 ELSE 0 END, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusOrderBySortOrder(@Param("course") Course course, @Param("status") String status);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Also load instructor eagerly when needed
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithInstructorById(@Param("id") Long id);
}
