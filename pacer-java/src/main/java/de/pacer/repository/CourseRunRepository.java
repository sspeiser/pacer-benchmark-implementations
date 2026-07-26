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

    // Find runs by course, optionally filtered by status, sorted by semester desc, study program asc, course level asc
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course AND (:status IS NULL OR LOWER(r.status) = LOWER(:status)) " +
           "ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "CASE WHEN r.semester IS NOT NULL THEN r.semester END DESC, " +
           "CASE WHEN r.studyProgram IS NOT NULL THEN r.studyProgram END ASC, " +
           "CASE WHEN r.courseLevel IS NOT NULL THEN r.courseLevel END ASC")
    List<CourseRun> findByCourseWithStatusFilter(@Param("course") Course course, @Param("status") String status);

    // Find runs by course and instructor (for "My runs" scope) — also fetches related data
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course AND r.instructor = :instructor ORDER BY r.startDate DESC")
    List<CourseRun> findByCourseAndInstructor(@Param("course") Course course, @Param("instructor") de.pacer.domain.User instructor);

    // Find active runs where user is the assigned instructor — for sidebar menu entries
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course AND r.instructor = :instructor AND LOWER(r.status) = 'active' " +
           "ORDER BY r.startDate DESC")
    List<CourseRun> findActiveRunsForInstructor(@Param("course") Course course, @Param("instructor") de.pacer.domain.User instructor);
}
