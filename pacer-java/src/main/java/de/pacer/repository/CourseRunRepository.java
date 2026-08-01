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

    // Sort: semester DESC (NULL last), studyProgram ASC (NULL last), courseLevel ASC (NULL last)
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "CASE WHEN r.studyProgram IS NULL THEN 1 ELSE 0 END, " +
           "r.studyProgram ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN 1 ELSE 0 END, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseSorted(@Param("course") Course course);

    // Filtered by status, same sort order
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.status = :status ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "CASE WHEN r.studyProgram IS NULL THEN 1 ELSE 0 END, " +
           "r.studyProgram ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN 1 ELSE 0 END, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusSorted(@Param("course") Course course, @Param("status") String status);

    // Filtered by assigned instructor (only returns runs that HAVE an instructor assigned)
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "AND r.instructor IS NOT NULL AND r.instructor.id = :instructorId ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "CASE WHEN r.studyProgram IS NULL THEN 1 ELSE 0 END, " +
           "r.studyProgram ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN 1 ELSE 0 END, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseAndInstructorSorted(@Param("course") Course course, @Param("instructorId") Long instructorId);

    // Check if the status column exists (for migration detection)
    @Query(value = "SELECT status FROM course_runs LIMIT 1", nativeQuery = true)
    List<String> checkStatusColumn();
}
