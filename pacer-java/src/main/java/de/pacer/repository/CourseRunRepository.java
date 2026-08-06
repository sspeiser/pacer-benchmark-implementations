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

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseWithInstructorOrderBySemesterDescStudyProgramAscCourseLevelAsc(@Param("course") Course course);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "AND (:status IS NULL OR r.status = :status) " +
           "ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseWithInstructorAndStatus(@Param("course") Course course,
                                                        @Param("status") String status);

    // Instructor-scoped query ("My runs")
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course " +
           "AND (:instructorId IS NULL OR r.instructor.id = :instructorId) " +
           "AND (:status IS NULL OR r.status = :status) " +
           "ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseInstructorAndStatus(@Param("course") Course course,
                                                    @Param("instructorId") Long instructorId,
                                                    @Param("status") String status);
}
