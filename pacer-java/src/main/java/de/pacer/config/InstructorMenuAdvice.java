package de.pacer.config;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.UserRepository;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ModelAttribute;

import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Supplies the per-run entries of the instructor menu: every <em>Active</em>
 * run of the course currently being viewed that the signed-in user is the
 * assigned instructor of. The value is derived from the request path, so any
 * page under {@code /courses/<slug>/...} gets the right run list without every
 * controller having to populate it.
 */
@ControllerAdvice
public class InstructorMenuAdvice {

    private static final Pattern SLUG_PATTERN = Pattern.compile("^/courses/([^/]+)(?:/|$)");

    private final CourseRepository courseRepository;
    private final CourseRunRepository courseRunRepository;
    private final UserRepository userRepository;

    public InstructorMenuAdvice(CourseRepository courseRepository,
                                CourseRunRepository courseRunRepository,
                                UserRepository userRepository) {
        this.courseRepository = courseRepository;
        this.courseRunRepository = courseRunRepository;
        this.userRepository = userRepository;
    }

    @ModelAttribute("instructorRuns")
    public List<CourseRun> instructorRuns(HttpServletRequest request, Authentication authentication) {
        if (authentication == null || !authentication.isAuthenticated()
                || "anonymousUser".equals(authentication.getPrincipal())) {
            return List.of();
        }
        Matcher matcher = SLUG_PATTERN.matcher(request.getRequestURI());
        if (!matcher.find()) return List.of();

        Course course = courseRepository.findBySlug(matcher.group(1)).orElse(null);
        if (course == null) return List.of();

        User user = userRepository.findByEmail(authentication.getName()).orElse(null);
        if (user == null) return List.of();

        return courseRunRepository.findActiveByInstructor(course, user.getId());
    }
}
