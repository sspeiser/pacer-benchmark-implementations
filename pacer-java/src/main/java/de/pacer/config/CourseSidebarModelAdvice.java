package de.pacer.config;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseUser;
import de.pacer.domain.User;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.CourseUserRepository;
import de.pacer.repository.UserRepository;
import de.pacer.web.CourseContext;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.security.authentication.AnonymousAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ModelAttribute;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Populates the instructor menu for every course-scoped page.
 *
 * <p>The sidebar shows one entry per Active run the signed-in user is the
 * assigned instructor of. That list has to appear on every page that renders
 * the sidebar (participant pages as well as instructor pages), so instead of
 * threading it through every controller handler it is derived here from the
 * request URI and the current authentication, and exposed as the
 * {@code instructorActiveRuns} model attribute.</p>
 *
 * <p>Requests that are not course-scoped, or made by a user who does not
 * instruct the course, simply leave the attribute unset/empty — the sidebar
 * template only renders the per-run entries when it is present.</p>
 */
@ControllerAdvice
public class CourseSidebarModelAdvice {

    /** Matches /courses/{slug} and /courses/{slug}/anything/deeper. */
    private static final Pattern COURSE_PATH = Pattern.compile("^/courses/([^/]+)(/.*)?$");

    private final CourseRepository courseRepository;
    private final CourseUserRepository courseUserRepository;
    private final CourseRunRepository courseRunRepository;
    private final UserRepository userRepository;

    public CourseSidebarModelAdvice(CourseRepository courseRepository,
                                    CourseUserRepository courseUserRepository,
                                    CourseRunRepository courseRunRepository,
                                    UserRepository userRepository) {
        this.courseRepository = courseRepository;
        this.courseUserRepository = courseUserRepository;
        this.courseRunRepository = courseRunRepository;
        this.userRepository = userRepository;
    }

    @ModelAttribute
    public void addInstructorRunMenu(HttpServletRequest request, Model model) {
        if (model.containsAttribute("instructorActiveRuns")) {
            return;
        }
        Matcher m = COURSE_PATH.matcher(request.getRequestURI());
        if (!m.matches()) {
            return;
        }
        Course course = courseRepository.findBySlug(m.group(1)).orElse(null);
        if (course == null) {
            return;
        }

        Authentication auth = SecurityContextHolder.getContext().getAuthentication();
        if (auth == null || !auth.isAuthenticated() || auth instanceof AnonymousAuthenticationToken
                || !(auth.getPrincipal() instanceof UserDetails principal)) {
            return;
        }
        User user = userRepository.findByEmail(principal.getUsername()).orElse(null);
        if (user == null) {
            return;
        }

        CourseUser cu = courseUserRepository.findByUserAndCourse(user, course).orElse(null);
        CourseContext ctx = CourseContext.from(course, cu, user.isStaff());
        if (!ctx.canInstruct()) {
            model.addAttribute("instructorActiveRuns", List.of());
            return;
        }

        List<CourseRun> activeRuns = new ArrayList<>(courseRunRepository.findActiveByInstructor(user));
        activeRuns.sort(Comparator.comparing(CourseRun::getStartDate));
        model.addAttribute("instructorActiveRuns", activeRuns);
    }
}
