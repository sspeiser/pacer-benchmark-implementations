package de.pacer.repository;

import de.pacer.domain.CourseRun;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;

@Repository
public interface CourseRunRepository extends JpaRepository<CourseRun, Long> {

    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(Long id);

    List<CourseRun> findByCourseOrderById(de.pacer.domain.Course course);

    List<CourseRun> findByCourseOrderByStartDate(de.pacer.domain.Course course);

    List<CourseRun> findByCourseAndStatus(de.pacer.domain.Course course, String status);

    int countByCourse(de.pacer.domain.Course course);
}
