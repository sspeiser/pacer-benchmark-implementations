package de.pacer.controller;

import de.pacer.domain.Course;
import de.pacer.domain.User;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.UserRepository;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.servlet.HandlerMapping;

import java.util.List;
import java.util.Map;

/** Supplies the instructor's active, assigned runs to every course sidebar. */
@ControllerAdvice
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
    public Object instructorRuns(HttpServletRequest request,
                                 @AuthenticationPrincipal UserDetails principal) {
        if (principal == null) return List.of();
        Object value = request.getAttribute(HandlerMapping.URI_TEMPLATE_VARIABLES_ATTRIBUTE);
        if (!(value instanceof Map<?, ?> variables)) return List.of();
        Object rawSlug = variables.get("slug");
        if (rawSlug == null) return List.of();
        Course course = courseRepository.findBySlug(rawSlug.toString()).orElse(null);
        User user = userRepository.findByEmail(principal.getUsername()).orElse(null);
        if (course == null || user == null) return List.of();
        return courseRunRepository.findActiveByCourseAndInstructor(course, user);
    }
}
