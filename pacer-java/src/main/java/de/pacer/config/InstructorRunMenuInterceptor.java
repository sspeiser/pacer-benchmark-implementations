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

import java.util.Comparator;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Puts the signed-in user's *Active* runs (those they are the assigned
 * instructor of) for the path's course on the request as "myRuns", so the
 * course sidebar can offer a direct entry to each run's overview.
 */
@Component
public class InstructorRunMenuInterceptor implements HandlerInterceptor {

    private static final Pattern COURSE_PATH = Pattern.compile("^/courses/([^/]+)(/.*)?$");

    private final CourseRepository courseRepository;
    private final UserRepository userRepository;
    private final CourseRunRepository courseRunRepository;

    public InstructorRunMenuInterceptor(CourseRepository courseRepository,
                                        UserRepository userRepository,
                                        CourseRunRepository courseRunRepository) {
        this.courseRepository = courseRepository;
        this.userRepository = userRepository;
        this.courseRunRepository = courseRunRepository;
    }

    @Override
    public boolean preHandle(HttpServletRequest request, HttpServletResponse response, Object handler) {
        Authentication auth = SecurityContextHolder.getContext().getAuthentication();
        if (auth == null || !auth.isAuthenticated() || "anonymousUser".equals(auth.getPrincipal())) {
            return true;
        }
        try {
            Matcher matcher = COURSE_PATH.matcher(request.getRequestURI());
            if (!matcher.matches()) return true;

            Course course = courseRepository.findBySlug(matcher.group(1)).orElse(null);
            User user = userRepository.findByEmail(auth.getName()).orElse(null);
            if (course == null || user == null) return true;

            List<CourseRun> myRuns = courseRunRepository.findByCourseOrderByStartDate(course).stream()
                    .filter(r -> "active".equals(r.getStatus()))
                    .filter(r -> r.getInstructor() != null
                            && r.getInstructor().getId().equals(user.getId()))
                    .sorted(Comparator.comparing(CourseRun::getStartDate)
                            .thenComparing(CourseRun::getId))
                    .toList();

            request.setAttribute("myRuns", myRuns);
        } catch (Exception ignored) {
            // The menu enhancement must never break the page it decorates.
        }
        return true;
    }
}
