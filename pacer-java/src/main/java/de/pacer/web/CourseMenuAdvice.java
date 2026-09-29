package de.pacer.web;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.UserRepository;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ModelAttribute;

import java.util.Comparator;
import java.util.List;

/**
 * Populates {@code menuRuns} — the *Active* runs of the current course whose
 * assigned instructor is the signed-in user — so the course sidebar can offer
 * a direct entry to each of them.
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

    @ModelAttribute("menuRuns")
    public List<CourseRun> menuRuns(HttpServletRequest request) {
        try {
            String path = request.getRequestURI();
            if (!path.startsWith("/courses/")) return null;
            String[] parts = path.substring("/courses/".length()).split("/");
            if (parts.length == 0 || parts[0].isEmpty()
                    || parts[0].startsWith("instructor")) return null;
            String slug = parts[0];

            Authentication auth = SecurityContextHolder.getContext().getAuthentication();
            if (auth == null || !auth.isAuthenticated()
                    || auth.getPrincipal() == null || "anonymousUser".equals(auth.getPrincipal())) {
                return null;
            }

            Course course = courseRepository.findBySlug(slug).orElse(null);
            User user = userRepository.findByEmail(auth.getName()).orElse(null);
            if (course == null || user == null) return null;

            return courseRunRepository.findByCourseWithInstructor(course).stream()
                    .filter(r -> r.getStatus() != null
                            && "active".equalsIgnoreCase(r.getStatus().trim()))
                    .filter(r -> r.getInstructor() != null
                            && user.getId().equals(r.getInstructor().getId()))
                    .sorted(Comparator.comparing(CourseRun::getStartDate)
                            .thenComparing(CourseRun::getId))
                    .toList();
        } catch (Exception e) {
            return null;
        }
    }
}
