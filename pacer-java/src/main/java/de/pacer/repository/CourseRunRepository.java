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

    /** All runs of the course with instructor eagerly loaded, sorted as above. */
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "CASE WHEN r.semester IS NOT NULL THEN r.semester END DESC, " +
           "CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END ASC")
    List<CourseRun> findByCourseSorted(@Param("course") Course course);

    /** Runs filtered by status with instructor eagerly loaded, sorted as above. */
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.status = :status ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "CASE WHEN r.semester IS NOT NULL THEN r.semester END DESC, " +
           "CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END ASC")
    List<CourseRun> findByCourseAndStatusSorted(@Param("course") Course course, @Param("status") String status);

    /** Runs assigned to a given instructor with eager load, sorted as above. */
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.instructor = :instructor ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "CASE WHEN r.semester IS NOT NULL THEN r.semester END DESC, " +
           "CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END ASC")
    List<CourseRun> findByCourseAndInstructorSorted(@Param("course") Course course, @Param("instructor") User instructor);

    /** Runs assigned to a given instructor and matching status with eager load, sorted as above. */
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.instructor = :instructor AND r.status = :status ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "CASE WHEN r.semester IS NOT NULL THEN r.semester END DESC, " +
           "CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END ASC")
    List<CourseRun> findByCourseAndInstructorAndStatusSorted(@Param("course") Course course,
                                                              @Param("instructor") User instructor,
                                                              @Param("status") String status);
}
