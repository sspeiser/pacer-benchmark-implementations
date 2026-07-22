package de.pacer.repository;

import de.pacer.domain.Material;
import de.pacer.domain.Unit;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;
import java.util.Optional;

public interface MaterialRepository extends JpaRepository<Material, Long> {
    List<Material> findByUnitOrderByDisplayOrder(Unit unit);
    Optional<Material> findByIdAndUnit(Long id, Unit unit);
}
