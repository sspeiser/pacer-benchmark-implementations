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

// Supplies the course sidebar's "one entry per Active run the signed-in user
// instructs" list on every /courses/{slug}/... request, since the sidebar
// fragment is shared across controllers.
@ControllerAdvice(basePackages = "de.pacer.controller")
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

        User user = userRepository.findByEmail(principal.getUsername()).orElse(null);
        if (user == null) return List.of();

        Course course = courseRepository.findBySlug(slug).orElse(null);
        if (course == null) return List.of();

        return courseRunRepository.findByCourseAndInstructorAndStatusOrderByStartDate(course, user, "active");
    }
}
