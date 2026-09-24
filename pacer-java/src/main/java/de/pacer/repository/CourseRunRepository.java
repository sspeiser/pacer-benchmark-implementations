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

    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findAllByCourseSorted(@Param("course") Course course);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "AND r.status = :status ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findAllByCourseAndStatusSorted(@Param("course") Course course, @Param("status") CourseRun.Status status);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "AND r.status IN :statuses ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findAllByCourseAndStatusesSorted(@Param("course") Course course, @Param("statuses") List<CourseRun.Status> statuses);

    // For instructor filter: find runs where the assigned instructor matches or all runs if no filter
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "AND (:instructorEmail IS NULL OR r.instructor.email = :instructorEmail) " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findAllByCourseAndInstructor(@Param("course") Course course, @Param("instructorEmail") String instructorEmail);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "AND (:instructorEmail IS NULL OR r.instructor.email = :instructorEmail) " +
           "AND r.status = :status " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findAllByCourseAndInstructorAndStatus(@Param("course") Course course, @Param("instructorEmail") String instructorEmail, @Param("status") CourseRun.Status status);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "AND (:instructorEmail IS NULL OR r.instructor.email = :instructorEmail) " +
           "AND r.status IN :statuses " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findAllByCourseAndInstructorAndStatuses(@Param("course") Course course, @Param("instructorEmail") String instructorEmail, @Param("statuses") List<CourseRun.Status> statuses);

    // For the scope narrow: count runs assigned to a specific instructor
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND (:instructorEmail IS NULL OR r.instructor.email = :instructorEmail)")
    long countByCourseAndInstructor(@Param("course") Course course, @Param("instructorEmail") String instructorEmail);
}
