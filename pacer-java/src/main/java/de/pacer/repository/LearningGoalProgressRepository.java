package de.pacer.repository;

import de.pacer.domain.LearningGoal;
import de.pacer.domain.LearningGoalProgress;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;
import java.util.Set;

public interface LearningGoalProgressRepository extends JpaRepository<LearningGoalProgress, Long> {
    Optional<LearningGoalProgress> findByUserAndLearningGoal(User user, LearningGoal learningGoal);

    @Query("SELECT lgp FROM LearningGoalProgress lgp WHERE lgp.user = :user AND lgp.learningGoal.unit.course.id = :courseId")
    List<LearningGoalProgress> findByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    @Query("SELECT lgp.learningGoal.id FROM LearningGoalProgress lgp WHERE lgp.user = :user AND lgp.learningGoal.unit.id = :unitId")
    Set<Long> findAchievedGoalIdsByUserAndUnit(@Param("user") User user, @Param("unitId") Long unitId);

    long countByUserAndLearningGoalUnit(User user, de.pacer.domain.Unit unit);
}
