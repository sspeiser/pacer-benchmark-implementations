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

    /** Find runs for a course, sorted by semester desc (nulls last), studyProgram asc, courseLevel asc. */
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course ORDER BY " +
           "CASE WHEN r.semester IS NULL OR r.semester = '' THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "r.studyProgram ASC, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseSorted(@Param("course") Course course);

    /** Find runs filtered by status, with instructor eagerly loaded. */
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.status = :status ORDER BY " +
           "CASE WHEN r.semester IS NULL OR r.semester = '' THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "r.studyProgram ASC, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusSorted(@Param("course") Course course, @Param("status") String status);

    /** Find runs for a course with instructor eagerly loaded. */
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course ORDER BY " +
           "CASE WHEN r.semester IS NULL OR r.semester = '' THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "r.studyProgram ASC, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseSortedWithInstructor(@Param("course") Course course);
}
