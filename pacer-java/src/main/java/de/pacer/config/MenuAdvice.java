package de.pacer.config;

import de.pacer.controller.CourseController;
import de.pacer.controller.InstructorController;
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
 * Populates the left-hand course menu with a direct entry for each Active course
 * run the signed-in user is the assigned instructor of. Scoped to the controllers
 * that render the course sidebar so it runs only where the menu is shown.
 */
@ControllerAdvice(assignableTypes = {InstructorController.class, CourseController.class})
public class MenuAdvice {

    private final UserRepository userRepository;
    private final CourseRepository courseRepository;
    private final CourseRunRepository courseRunRepository;

    public MenuAdvice(UserRepository userRepository,
                      CourseRepository courseRepository,
                      CourseRunRepository courseRunRepository) {
        this.userRepository = userRepository;
        this.courseRepository = courseRepository;
        this.courseRunRepository = courseRunRepository;
    }

    @ModelAttribute
    public void addMenuActiveRuns(HttpServletRequest request,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model) {
        if (principal == null) return;
        @SuppressWarnings("unchecked")
        Map<String, String> vars = (Map<String, String>)
                request.getAttribute(HandlerMapping.URI_TEMPLATE_VARIABLES_ATTRIBUTE);
        if (vars == null) return;
        String slug = vars.get("slug");
        if (slug == null) return;

        User user = userRepository.findByEmail(principal.getUsername()).orElse(null);
        Course course = courseRepository.findBySlug(slug).orElse(null);
        if (user == null || course == null) return;

        List<CourseRun> runs = courseRunRepository.findByCourseWithInstructor(course).stream()
                .filter(r -> "active".equalsIgnoreCase(r.getStatus()))
                .filter(r -> r.getInstructor() != null && r.getInstructor().getId().equals(user.getId()))
                .sorted(Comparator.comparing(r -> r.getTitle() == null ? "" : r.getTitle(),
                        String.CASE_INSENSITIVE_ORDER))
                .toList();
        model.addAttribute("menuActiveRuns", runs);
    }
}
