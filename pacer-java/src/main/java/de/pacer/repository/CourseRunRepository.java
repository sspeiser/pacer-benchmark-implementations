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

    // All runs for a course with new ordering: semester DESC, study_program ASC, course_level ASC;
    // NULL semester sorts last. Semester is NULL → last in DESC order.
    @Query("""
            SELECT r FROM CourseRun r 
            WHERE r.course = :course
            ORDER BY 
                CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END,
                r.semester DESC,
                COALESCE(r.studyProgram, '') ASC,
                COALESCE(r.courseLevel, '') ASC
            """)
    List<CourseRun> findByCourseWithOrdering(@Param("course") Course course);

    // Filtered by status with ordering
    @Query("""
            SELECT r FROM CourseRun r 
            WHERE r.course = :course AND LOWER(r.status) = LOWER(:status)
            ORDER BY 
                CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END,
                r.semester DESC,
                COALESCE(r.studyProgram, '') ASC,
                COALESCE(r.courseLevel, '') ASC
            """)
    List<CourseRun> findByCourseAndStatusWithOrdering(@Param("course") Course course, @Param("status") String status);

    // Scoped to a particular instructor (assigned instructor ID) with ordering
    @Query("""
            SELECT r FROM CourseRun r 
            WHERE r.course = :course AND r.instructor.id = :instructorId
            ORDER BY 
                CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END,
                r.semester DESC,
                COALESCE(r.studyProgram, '') ASC,
                COALESCE(r.courseLevel, '') ASC
            """)
    List<CourseRun> findByCourseAndInstructorWithOrdering(@Param("course") Course course, @Param("instructorId") Long instructorId);

    // Scoped to particular instructor with status filter and ordering
    @Query("""
            SELECT r FROM CourseRun r 
            WHERE r.course = :course AND r.instructor.id = :instructorId AND LOWER(r.status) = LOWER(:status)
            ORDER BY 
                CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END,
                r.semester DESC,
                COALESCE(r.studyProgram, '') ASC,
                COALESCE(r.courseLevel, '') ASC
            """)
    List<CourseRun> findByCourseAndInstructorAndStatusWithOrdering(
            @Param("course") Course course, 
            @Param("instructorId") Long instructorId, 
            @Param("status") String status);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Eagerly loads course and instructor for form rendering
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithInstructorById(@Param("id") Long id);
}
