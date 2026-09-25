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

    // Find all runs for a course (with status filter support)
    List<CourseRun> findByCourseOrderBySemesterDescStudyProgramAscCourseLevelAsc(Course course);
    
    @Query(value = "SELECT r FROM CourseRun r WHERE r.course.id = :courseId ORDER BY " +
                   "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
                   "r.semester DESC, " +
                   "r.studyProgram ASC, " +
                   "r.courseLevel ASC")
    List<CourseRun> findByCourseSorted(@Param("courseId") Long courseId);

    // With status filter
    @Query(value = "SELECT r FROM CourseRun r WHERE r.course.id = :courseId AND r.status = :status ORDER BY " +
                   "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
                   "r.semester DESC, " +
                   "r.studyProgram ASC, " +
                   "r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusSorted(@Param("courseId") Long courseId, 
                                                @Param("status") CourseRun.Status status);

    // Filter by instructor (scope = "My runs")
    @Query(value = "SELECT r FROM CourseRun r WHERE r.course.id = :courseId AND r.instructor.id = :instructorId ORDER BY " +
                   "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
                   "r.semester DESC, " +
                   "r.studyProgram ASC, " +
                   "r.courseLevel ASC")
    List<CourseRun> findByCourseAndInstructorSorted(@Param("courseId") Long courseId, 
                                                     @Param("instructorId") Long instructorId);

    // Filter by both status and instructor
    @Query(value = "SELECT r FROM CourseRun r WHERE r.course.id = :courseId AND r.status = :status AND r.instructor.id = :instructorId ORDER BY " +
                   "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
                   "r.semester DESC, " +
                   "r.studyProgram ASC, " +
                   "r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusAndInstructorSorted(@Param("courseId") Long courseId, 
                                                              @Param("status") CourseRun.Status status,
                                                              @Param("instructorId") Long instructorId);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Eagerly loads course and instructor
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithInstructorById(@Param("id") Long id);
}
