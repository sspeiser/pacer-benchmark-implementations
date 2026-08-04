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

    // Find by status for filtering
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.status = :status ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC NULLS LAST, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusOrderBySemesterDescStudyProgramAscCourseLevelAsc(
            @Param("course") Course course, @Param("status") String status);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Find all runs for a course (for the main list page)
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC NULLS LAST, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findAllByCourseOrderBySemesterDescStudyProgramAsc(
            @Param("course") Course course);

    // Count test dates for a run
    @Query("SELECT COUNT(td) FROM TestDate td WHERE td.courseRun = :run")
    long countTestDatesByCourseRun(@Param("run") de.pacer.domain.CourseRun run);
}
