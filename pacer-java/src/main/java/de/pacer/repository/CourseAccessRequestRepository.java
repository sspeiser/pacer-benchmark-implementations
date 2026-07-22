package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseAccessRequest;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface CourseAccessRequestRepository extends JpaRepository<CourseAccessRequest, Long> {
    Optional<CourseAccessRequest> findByUserAndCourse(User user, Course course);

    @Query("SELECT car FROM CourseAccessRequest car JOIN FETCH car.user WHERE car.course = :course ORDER BY car.requestedAt")
    List<CourseAccessRequest> findByCourseOrderByRequestedAt(@Param("course") Course course);

    boolean existsByUserAndCourse(User user, Course course);

    // Eagerly loads user/course so callers can check req.getUser()/req.getCourse()
    // without open-in-view; both are otherwise LAZY and their session closes with findById.
    @Query("SELECT car FROM CourseAccessRequest car JOIN FETCH car.user JOIN FETCH car.course WHERE car.id = :id")
    Optional<CourseAccessRequest> findWithUserAndCourseById(@Param("id") Long id);
}
