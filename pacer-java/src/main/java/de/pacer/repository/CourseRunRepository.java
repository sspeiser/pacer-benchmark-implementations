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

    // For the run list: sorted by semester DESC, studyProgram ASC, courseLevel ASC;
    // null semester sorts last (we use COALESCE with a value that sorts after real data).
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.course = :course " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "COALESCE(r.semester, '') DESC, " +
           "CASE WHEN r.studyProgram IS NULL THEN 1 ELSE 0 END, COALESCE(r.studyProgram, '') ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN 1 ELSE 0 END, COALESCE(r.courseLevel, '') ASC")
    List<CourseRun> findByCourseSorted(@Param("course") Course course);

    // With status filter
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.course = :course AND r.status = :status " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "COALESCE(r.semester, '') DESC, " +
           "CASE WHEN r.studyProgram IS NULL THEN 1 ELSE 0 END, COALESCE(r.studyProgram, '') ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN 1 ELSE 0 END, COALESCE(r.courseLevel, '') ASC")
    List<CourseRun> findByCourseAndStatusSorted(@Param("course") Course course, @Param("status") String status);
}
