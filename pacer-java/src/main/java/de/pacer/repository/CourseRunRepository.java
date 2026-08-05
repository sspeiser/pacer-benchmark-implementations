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

    // Find all runs of a course, sorted by semester DESC (NULLs last via CASE), studyProgram ASC, courseLevel ASC.
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course " +
           "ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END ASC, " +
           "r.semester DESC, " +
           "COALESCE(r.studyProgram, '_zzz_placeholder') ASC, " +
           "COALESCE(r.courseLevel, '_zzz_placeholder') ASC")
    List<CourseRun> findByCourseSorted(@Param("course") Course course);

    // Filter by status as well
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.status = :status " +
           "ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END ASC, " +
           "r.semester DESC, " +
           "COALESCE(r.studyProgram, '_zzz_placeholder') ASC, " +
           "COALESCE(r.courseLevel, '_zzz_placeholder') ASC")
    List<CourseRun> findByCourseAndStatusSorted(@Param("course") Course course, @Param("status") String status);

    // Filter by assigned instructor (email) as well  
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.assignedInstructor = :instructorEmail " +
           "ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END ASC, " +
           "r.semester DESC, " +
           "COALESCE(r.studyProgram, '_zzz_placeholder') ASC, " +
           "COALESCE(r.courseLevel, '_zzz_placeholder') ASC")
    List<CourseRun> findByCourseAndInstructorSorted(@Param("course") Course course, @Param("instructorEmail") String instructorEmail);

    // Both status and instructor filters
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.status = :status AND r.assignedInstructor = :instructorEmail " +
           "ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END ASC, " +
           "r.semester DESC, " +
           "COALESCE(r.studyProgram, '_zzz_placeholder') ASC, " +
           "COALESCE(r.courseLevel, '_zzz_placeholder') ASC")
    List<CourseRun> findByCourseAndStatusAndInstructorSorted(@Param("course") Course course, @Param("status") String status, @Param("instructorEmail") String instructorEmail);

    // Count runs with a given status
    long countByCourseAndStatus(Course course, String status);
}
