package de.pacer.repository;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Optional;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;

public interface CourseRunEnrollmentRepository extends JpaRepository<CourseRun, Long> { 
    Optional findByUserAndCourse Run(User user, Courserun course);  
}'''
