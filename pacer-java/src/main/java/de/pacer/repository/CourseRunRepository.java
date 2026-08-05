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

    // Find all runs for a course with sorting: semester DESC, study_program ASC, course_level ASC
    // Runs with null semester sort last. Eagerly fetches instructor and course.
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.course = :course ORDER BY " +
           "r.semester IS NULL ASC, r.semester DESC, " +
           "(CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END) ASC, " +
           "(CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END) ASC")
    List<CourseRun> findByCourseWithIdentitySort(@Param("course") Course course);

    // Filtered by status with identity sort
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.status = :status ORDER BY " +
           "r.semester IS NULL ASC, r.semester DESC, " +
           "(CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END) ASC, " +
           "(CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END) ASC")
    List<CourseRun> findByCourseAndStatusWithIdentitySort(@Param("course") Course course, @Param("status") String status);

    // Filtered by assigned instructor (instructor_id) with identity sort
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.instructor.id = :userId ORDER BY " +
           "r.semester IS NULL ASC, r.semester DESC, " +
           "(CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END) ASC, " +
           "(CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END) ASC")
    List<CourseRun> findByCourseAndInstructorIdWithIdentitySort(@Param("course") Course course, @Param("userId") Long userId);

    // Filtered by both status and instructor with identity sort
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.status = :status AND r.instructor.id = :userId ORDER BY " +
           "r.semester IS NULL ASC, r.semester DESC, " +
           "(CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END) ASC, " +
           "(CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END) ASC")
    List<CourseRun> findByCourseAndStatusAndInstructorIdWithIdentitySort(
            @Param("course") Course course,
            @Param("status") String status,
            @Param("userId") Long userId);
}
