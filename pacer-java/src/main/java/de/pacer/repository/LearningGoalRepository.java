package de.pacer.repository;

import de.pacer.domain.LearningGoal;
import de.pacer.domain.Unit;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;
import java.util.Optional;

public interface LearningGoalRepository extends JpaRepository<LearningGoal, Long> {
    List<LearningGoal> findByUnitOrderByDisplayOrder(Unit unit);
    Optional<LearningGoal> findByIdAndUnit(Long id, Unit unit);
}
