package de.pacer.repository;

import de.pacer.domain.ActivityLog;
import de.pacer.domain.Course;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface ActivityLogRepository extends JpaRepository<ActivityLog, Long> {
    List<ActivityLog> findByUserAndCourseOrderByCreatedAtDesc(User user, Course course);
}
