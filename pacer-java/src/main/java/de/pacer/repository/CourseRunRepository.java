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
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Eagerly loads both course and instructor for form rendering (open-in-view=false).
    @Query("SELECT DISTINCT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithCourseAndInstructorById(@Param("id") Long id);

    /** All runs of a course, sorted by semester DESC (nulls last), study_program ASC, course_level ASC. */
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor " +
            "WHERE r.course.id = :courseId " +
            "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
            "r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseSorted(@Param("courseId") Long courseId);

    /** Runs of a course filtered by status, same sort order. */
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor " +
            "WHERE r.course.id = :courseId AND r.status = :status " +
            "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
            "r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusSorted(@Param("courseId") Long courseId, @Param("status") String status);

    /** Runs of a course assigned to a given instructor, same sort order. */
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor " +
            "WHERE r.course.id = :courseId AND r.instructor.id = :instructorId " +
            "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
            "r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndInstructorSorted(@Param("courseId") Long courseId, @Param("instructorId") Long instructorId);

    /** Runs of a course assigned to a given instructor with status filter, same sort order. */
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor " +
            "WHERE r.course.id = :courseId AND r.instructor.id = :instructorId AND r.status = :status " +
            "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
            "r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndInstructorAndStatusSorted(
            @Param("courseId") Long courseId, @Param("instructorId") Long instructorId, @Param("status") String status);
}
