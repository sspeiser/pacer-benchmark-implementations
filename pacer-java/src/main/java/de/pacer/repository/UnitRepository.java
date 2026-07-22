package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.Unit;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;
import java.util.Optional;

public interface UnitRepository extends JpaRepository<Unit, Long> {
    List<Unit> findByCourseOrderByRunningNumber(Course course);
    Optional<Unit> findByCourseAndRunningNumber(Course course, int runningNumber);
    long countByCourse(Course course);
}
