package de.pacer.config;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.UserRepository;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ModelAttribute;

import java.util.List;

/**
 * Puts the signed-in instructor's Active runs — the runs they are the assigned
 * instructor of — on the model as {@code myInstructorRuns}, so the "Instructor"
 * section of the course sidebar (base.html) can offer a direct entry to each
 * run's overview. Pages outside /courses/{slug}/** get no attribute.
 */
@ControllerAdvice(basePackages = "de.pacer.controller")
public class InstructorRunMenuAdvice {

    private final CourseRepository courseRepository;
    private final CourseRunRepository courseRunRepository;
    private final UserRepository userRepository;

    public InstructorRunMenuAdvice(CourseRepository courseRepository,
                                   CourseRunRepository courseRunRepository,
                                   UserRepository userRepository) {
        this.courseRepository = courseRepository;
        this.courseRunRepository = courseRunRepository;
        this.userRepository = userRepository;
    }

    @ModelAttribute
    public void addMyInstructorRuns(HttpServletRequest request, Model model) {
        if (model.containsAttribute("myInstructorRuns")) {
            return;
        }
        Authentication auth = SecurityContextHolder.getContext().getAuthentication();
        if (auth == null || !auth.isAuthenticated() || "anonymousUser".equals(auth.getPrincipal())) {
            return;
        }
        String slug = courseSlug(request.getRequestURI());
        if (slug == null) {
            return;
        }
        Course course = courseRepository.findBySlug(slug).orElse(null);
        if (course == null) {
            return;
        }
        User user = userRepository.findByEmail(auth.getName()).orElse(null);
        if (user == null) {
            return;
        }
        List<CourseRun> runs = courseRunRepository
                .findByCourseAndInstructorAndStatusOrderByStartDate(course, user, "active");
        model.addAttribute("myInstructorRuns", runs);
    }

    // /courses/{slug}/... — the first path segment after "courses" is the slug.
    private String courseSlug(String uri) {
        if (uri == null) {
            return null;
        }
        String[] parts = uri.split("/");
        for (int i = 0; i + 1 < parts.length; i++) {
            if ("courses".equals(parts[i])) {
                String slug = parts[i + 1];
                return slug.isEmpty() ? null : slug;
            }
        }
        return null;
    }
}
