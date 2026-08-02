package de.pacer.repository;

import de.pacer.domain.Unit;
import de.pacer.domain.UnitProgress;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface UnitProgressRepository extends JpaRepository<UnitProgress, Long> {
    Optional<UnitProgress> findByUserAndUnit(User user, Unit unit);

    @Query("SELECT up FROM UnitProgress up WHERE up.user = :user AND up.unit.course.id = :courseId")
    List<UnitProgress> findByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    @Query("SELECT up FROM UnitProgress up JOIN FETCH up.unit WHERE up.user = :user AND up.unit.course.id = :courseId")
    List<UnitProgress> findByUserAndCourseIdFetchUnit(@Param("user") User user, @Param("courseId") Long courseId);

    // Fetch all unit progress for a course (any user) with units eagerly loaded.
    @Query("SELECT up FROM UnitProgress up JOIN FETCH up.unit WHERE up.unit.course.id = :courseId")
    List<UnitProgress> findAllByCourseWithUnit(@Param("courseId") Long courseId);
}
