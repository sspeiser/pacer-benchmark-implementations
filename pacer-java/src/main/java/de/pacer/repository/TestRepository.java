package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.Test;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;

public interface TestRepository extends JpaRepository<Test, Long> {
    @Query("SELECT t FROM Test t LEFT JOIN FETCH t.afterUnit WHERE t.course = :course ORDER BY t.runningNumber")
    List<Test> findByCourseOrderByRunningNumber(@Param("course") Course course);

}

