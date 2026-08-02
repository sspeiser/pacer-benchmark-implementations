

package de.pacer.repository;

import org.springframework.data.jpa.repository.JpaRepository;
import de.pacer.domain.User;

public interface CourseRunEnrollmentRepository extends JpaRepository<CourseRunEnrollment, Long> {
    long countByUser(User user);
}


