package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import org.springframework.data.domain.Sort;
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

    // Find all runs for a course with eager fetch of instructor, ordered for the list table
    @Query("""
            SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor
            WHERE r.course = :course
            ORDER BY
              CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END,
              r.semester DESC,
              COALESCE(r.studyProgram, ''),
              COALESCE(r.courseLevel, '')
            """)
    List<CourseRun> findAllByCourseWithInstructorOrdered(@Param("course") Course course);

    // Same but filtered by status
    @Query("""
            SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor
            WHERE r.course = :course AND LOWER(r.status) = LOWER(:status)
            ORDER BY
              CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END,
              r.semester DESC,
              COALESCE(r.studyProgram, ''),
              COALESCE(r.courseLevel, '')
            """)
    List<CourseRun> findByCourseAndStatusOrderedList(@Param("course") Course course,
                                                      @Param("status") String status);

    // Find runs assigned to a specific instructor (user), ordered
    @Query("""
            SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor
            WHERE r.course = :course AND r.instructor.id = :userId
            ORDER BY
              CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END,
              r.semester DESC,
              COALESCE(r.studyProgram, ''),
              COALESCE(r.courseLevel, '')
            """)
    List<CourseRun> findByCourseAndInstructorOrderedList(@Param("course") Course course,
                                                         @Param("userId") Long userId);

    // Find runs assigned to a specific instructor, filtered by status
    @Query("""
            SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor
            WHERE r.course = :course AND LOWER(r.status) = LOWER(:status) AND r.instructor.id = :userId
            ORDER BY
              CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END,
              r.semester DESC,
              COALESCE(r.studyProgram, ''),
              COALESCE(r.courseLevel, '')
            """)
    List<CourseRun> findByCourseAndStatusAndInstructorOrderedList(@Param("course") Course course,
                                                                   @Param("status") String status,
                                                                   @Param("userId") Long userId);
}
