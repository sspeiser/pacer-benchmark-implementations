package de.pacer.controller;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.UserRepository;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.servlet.HandlerMapping;

import java.util.Comparator;
import java.util.List;
import java.util.Map;

/**
 * Populates the left-hand course menu with a direct entry per Active course run
 * the signed-in user is the assigned instructor of. Runs for every course-scoped
 * request (those carrying a {slug} path variable); the sidebar fragment reads
 * {@code sidebarRuns} to render the entries inside the instructor section.
 */
@ControllerAdvice
public class SidebarAdvice {

    private final CourseRepository courseRepository;
    private final CourseRunRepository courseRunRepository;
    private final UserRepository userRepository;

    public SidebarAdvice(CourseRepository courseRepository,
                         CourseRunRepository courseRunRepository,
                         UserRepository userRepository) {
        this.courseRepository = courseRepository;
        this.courseRunRepository = courseRunRepository;
        this.userRepository = userRepository;
    }

    @ModelAttribute
    public void addSidebarRuns(Model model,
                               @AuthenticationPrincipal UserDetails principal,
                               HttpServletRequest request) {
        if (principal == null) return;

        @SuppressWarnings("unchecked")
        Map<String, String> vars = (Map<String, String>)
                request.getAttribute(HandlerMapping.URI_TEMPLATE_VARIABLES_ATTRIBUTE);
        String slug = vars == null ? null : vars.get("slug");
        if (slug == null) return;

        Course course = courseRepository.findBySlug(slug).orElse(null);
        User user = userRepository.findByEmail(principal.getUsername()).orElse(null);
        if (course == null || user == null) return;

        List<CourseRun> runs = courseRunRepository.findByCourseWithInstructor(course).stream()
                .filter(r -> "active".equalsIgnoreCase(r.getStatus()))
                .filter(r -> r.getInstructor() != null && r.getInstructor().getId().equals(user.getId()))
                .sorted(Comparator.comparing(CourseRun::getTitle, Comparator.nullsLast(String.CASE_INSENSITIVE_ORDER)))
                .toList();
        model.addAttribute("sidebarRuns", runs);
    }
}
