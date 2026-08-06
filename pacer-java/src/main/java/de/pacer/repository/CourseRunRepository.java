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
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Find all runs of a course with instructor eagerly loaded, ordered by semester desc, studyProgram asc, courseLevel asc
    // Note: null semesters sort last using COALESCE
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor JOIN FETCH r.course WHERE r.course = :course ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findAllByCourseWithSorting(@Param("course") Course course);

    // Find runs assigned to a specific instructor with course loaded (only if instructor is actually set)
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor JOIN FETCH r.course WHERE r.course = :course AND r.instructor.id = :instructorId ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndInstructorId(@Param("course") Course course, @Param("instructorId") Long instructorId);

    // Find all runs with status filter and sorting
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor JOIN FETCH r.course WHERE r.course = :course AND r.status = :status ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatus(@Param("course") Course course, @Param("status") CourseRun.Status status);

    // Find runs assigned to specific instructor with status filter
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor JOIN FETCH r.course WHERE r.course = :course AND r.instructor.id = :instructorId AND r.status = :status ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndInstructorIdAndStatus(@Param("course") Course course, @Param("instructorId") Long instructorId, @Param("status") CourseRun.Status status);
}
