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

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course ORDER BY r.semester DESC NULLS LAST, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseWithInstructor(@Param("course") Course course);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.status = :status ORDER BY r.semester DESC NULLS LAST, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusWithInstructor(@Param("course") Course course, @Param("status") String status);

    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.instructor = :instructor AND r.status = 'active' ORDER BY r.semester DESC NULLS LAST")
    List<CourseRun> findActiveByCourseAndInstructor(@Param("course") Course course, @Param("instructor") User instructor);
}
