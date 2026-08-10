package de.pacer.controller;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.UserRepository;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.bind.annotation.PathVariable;

import java.util.List;

/** Supplies the assigned active-run shortcuts to every course sidebar. */
@ControllerAdvice(assignableTypes = {CourseController.class, InstructorController.class})
public class CourseNavigationAdvice {
    private final CourseRepository courseRepository;
    private final CourseRunRepository courseRunRepository;
    private final UserRepository userRepository;

    public CourseNavigationAdvice(CourseRepository courseRepository,
                                  CourseRunRepository courseRunRepository,
                                  UserRepository userRepository) {
        this.courseRepository = courseRepository;
        this.courseRunRepository = courseRunRepository;
        this.userRepository = userRepository;
    }

    @ModelAttribute("instructorRuns")
    public List<CourseRun> instructorRuns(@PathVariable(required = false) String slug,
                                          @AuthenticationPrincipal UserDetails principal) {
        if (slug == null || principal == null) return List.of();
        return courseRepository.findBySlug(slug)
                .flatMap(course -> userRepository.findByEmail(principal.getUsername())
                        .map(user -> courseRunRepository
                                .findByCourseAndInstructorAndStatusIgnoreCaseOrderByStartDate(
                                        course, user, "active")))
                .orElseGet(List::of);
    }
}
