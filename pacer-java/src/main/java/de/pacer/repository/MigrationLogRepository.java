package de.pacer.repository;

import de.pacer.domain.MigrationLog;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

@Repository
public interface MigrationLogRepository extends JpaRepository<MigrationLog, String> {
}
