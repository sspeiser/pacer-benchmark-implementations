package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;

@Repository
public interface CourseRunRepository extends JpaRepository<CourseRun, Long> {
    List<CourseRun> findByCourseOrderByStartDate(Course course);
    List<CourseRun> findByCourseAndEnrollmentOpenTrue(Course course);

    // Fetch with eager loading for instructor and course relations needed in views
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithInstructorById(@Param("id") Long id);

    /** Order by semester DESC, study_program ASC, course_level ASC (excluding blanks which sort last) */
    List<CourseRun> findByCourseOrderBySemesterDescStudyProgramAscCourseLevelAsc(Course course);

    // Filter options for list view
    List<CourseRun> findByCourseAndStatusInOrderById(Course course, java.util.List<String> statuses, Course c2);  // c2 for JPQL params

    @Query("SELECT r FROM CourseRun r WHERE r.course = :course ORDER BY r.id DESC")  // reverse id to get newest first when filtering
    List<CourseRun> findByCourseOrderByIdDesc(Course course);

    @Query("SELECT COUNT(r) FROM CourseRun r WHERE r.course = :course AND r.enrollmentOpen = true")
    long countEnrollmentsByOpen(@Param("course") Course course);

    @Query("SELECT COUNT(cue) FROM CourseUser cue JOIN cue.user u " +
            "WHERE cue.course.id = :cId AND ((cue.isParticipant = 1 OR cue.isInstructor = 1) AND NOT (:includeAll IS FALSE)) OR :includeAll IS TRUE")
    long countParticipants(@Param("course") Long cId, @Param("includeAll") boolean includeAll);

    Optional<CourseRun> findByCourseAndTitle(Course course, String title);
}