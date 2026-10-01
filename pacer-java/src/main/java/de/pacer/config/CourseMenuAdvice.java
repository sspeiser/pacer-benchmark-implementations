package de.pacer.config;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.UserRepository;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.bind.annotation.PathVariable;

import java.util.List;

/**
 * Supplies the sidebar with the Active course runs the signed-in user is the
 * assigned instructor of, so the course menu can offer a direct entry into each
 * run's overview (spec 003). A no-op on requests that carry no course slug or
 * no authenticated user.
 */
@ControllerAdvice
public class CourseMenuAdvice {

    private final CourseRepository courseRepository;
    private final UserRepository userRepository;
    private final CourseRunRepository courseRunRepository;

    public CourseMenuAdvice(CourseRepository courseRepository,
                            UserRepository userRepository,
                            CourseRunRepository courseRunRepository) {
        this.courseRepository = courseRepository;
        this.userRepository = userRepository;
        this.courseRunRepository = courseRunRepository;
    }

    @ModelAttribute("activeRuns")
    public List<CourseRun> activeRuns(@PathVariable(required = false) String slug,
                                      @AuthenticationPrincipal UserDetails principal) {
        if (slug == null || principal == null) {
            return List.of();
        }
        Course course = courseRepository.findBySlug(slug).orElse(null);
        if (course == null) {
            return List.of();
        }
        User user = userRepository.findByEmail(principal.getUsername()).orElse(null);
        if (user == null) {
            return List.of();
        }
        return courseRunRepository.findActiveRunsByCourseAndInstructor(course, user.getId());
    }
}
