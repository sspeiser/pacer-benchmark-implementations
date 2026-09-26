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
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ModelAttribute;

import java.util.List;

/**
 * Puts the signed-in user's active, self-instructed runs of the course of a
 * /courses/{slug}/... request on the model as "myRuns" so the course sidebar
 * can render a direct entry to each run's overview.
 */
@ControllerAdvice
public class MyRunNavAdvice {

    private final CourseRepository courseRepository;
    private final UserRepository userRepository;
    private final CourseRunRepository courseRunRepository;

    public MyRunNavAdvice(CourseRepository courseRepository,
                          UserRepository userRepository,
                          CourseRunRepository courseRunRepository) {
        this.courseRepository = courseRepository;
        this.userRepository = userRepository;
        this.courseRunRepository = courseRunRepository;
    }

    @ModelAttribute
    public void addMyRuns(Model model, HttpServletRequest request) {
        if (model.asMap().containsKey("myRuns")) return;

        String uri = request.getRequestURI();
        if (uri == null || !uri.startsWith("/courses/")) return;
        String[] segments = uri.substring("/courses/".length()).split("/", 2);
        if (segments.length < 1 || segments[0].isBlank()) return;
        String slug = segments[0];

        Authentication auth = SecurityContextHolder.getContext().getAuthentication();
        if (auth == null || !auth.isAuthenticated() || auth.getName() == null) return;

        Course course = courseRepository.findBySlug(slug).orElse(null);
        if (course == null) return;
        // principal.getName() is the email address.
        User user = userRepository.findByEmail(auth.getName()).orElse(null);
        if (user == null) return;

        List<CourseRun> myRuns = courseRunRepository.findByCourseOrderByStartDate(course).stream()
                .filter(r -> "active".equals(r.getStatus()))
                .filter(r -> r.getInstructor() != null
                        && r.getInstructor().getId().equals(user.getId()))
                .toList();
        model.addAttribute("myRuns", myRuns);
    }
}
