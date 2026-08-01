package de.pacer.repository;

import de.pacer.domain.*;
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

    List<CourseRun> findByCourseOrderBySemesterDescStudyProgramAscCourseLevelAscIdDesc(Course course);

    // Filtered queries for the list page with status filter (status is case-insensitive, stored as lowercase)
    @Query("""
        SELECT r FROM CourseRun r
        WHERE r.course = :course
          AND (:statusParam IS NULL OR lower(r.status) = :statusParam.toLowerCase())
        ORDER BY r.semester DESC, COALESCE(r.studyProgram, '') ASC, COALESCE(r.courseLevel, '') ASC, r.id DESC""")
    List<CourseRun> findByCourseWithStatusFilter(@Param("course") Course course, @Param("statusParam") String status);

}
