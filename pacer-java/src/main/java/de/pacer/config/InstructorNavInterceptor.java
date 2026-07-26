package de.pacer.config;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.UserRepository;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.stereotype.Component;
import org.springframework.web.servlet.HandlerInterceptor;
import org.springframework.web.servlet.ModelAndView;

import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

// Populates "myActiveRuns" (the Active course runs the signed-in user instructs) on every
// courses/* view so the course-sidebar fragment can list them, without every controller
// that renders that fragment having to look it up itself.
@Component
public class InstructorNavInterceptor implements HandlerInterceptor {

    private static final Pattern SLUG_PATTERN = Pattern.compile("^/courses/([^/]+)/.*");

    private final CourseRepository courseRepository;
    private final CourseRunRepository courseRunRepository;
    private final UserRepository userRepository;

    public InstructorNavInterceptor(CourseRepository courseRepository,
                                    CourseRunRepository courseRunRepository,
                                    UserRepository userRepository) {
        this.courseRepository = courseRepository;
        this.courseRunRepository = courseRunRepository;
        this.userRepository = userRepository;
    }

    @Override
    public void postHandle(HttpServletRequest request, HttpServletResponse response, Object handler,
                           ModelAndView modelAndView) {
        if (modelAndView == null || modelAndView.getViewName() == null
                || !modelAndView.getViewName().startsWith("courses/")) {
            return;
        }

        Matcher matcher = SLUG_PATTERN.matcher(request.getRequestURI());
        if (!matcher.matches()) return;

        Authentication auth = SecurityContextHolder.getContext().getAuthentication();
        if (auth == null || !auth.isAuthenticated() || "anonymousUser".equals(auth.getPrincipal())) return;

        Course course = courseRepository.findBySlug(matcher.group(1)).orElse(null);
        if (course == null) return;
        User user = userRepository.findByEmail(auth.getName()).orElse(null);
        if (user == null) return;

        List<CourseRun> myActiveRuns = courseRunRepository.findByCourseAndInstructorAndStatusOrderByTitle(
                course, user, "active");
        modelAndView.addObject("myActiveRuns", myActiveRuns);
    }
}
