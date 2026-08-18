package de.pacer.config;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseUser;
import de.pacer.domain.User;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.CourseUserRepository;
import de.pacer.repository.UserRepository;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ModelAttribute;

import java.util.Comparator;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Puts the signed-in user's Active course runs (the ones they are the assigned
 * instructor of) into the model as {@code instructorMenuRuns}, for the
 * per-run entries of the instructor section of the course sidebar.
 *
 * Only requests under /courses/{slug} contribute a value; everything else gets
 * an empty list so the menu entries never appear outside a course.
 */
@ControllerAdvice
public class InstructorMenuAdvice {

    private static final Pattern COURSE_PATH = Pattern.compile("^/courses/([^/]+)(/.*)?$");

    private final UserRepository userRepository;
    private final CourseRepository courseRepository;
    private final CourseUserRepository courseUserRepository;
    private final CourseRunRepository courseRunRepository;

    public InstructorMenuAdvice(UserRepository userRepository,
                                CourseRepository courseRepository,
                                CourseUserRepository courseUserRepository,
                                CourseRunRepository courseRunRepository) {
        this.userRepository = userRepository;
        this.courseRepository = courseRepository;
        this.courseUserRepository = courseUserRepository;
        this.courseRunRepository = courseRunRepository;
    }

    @ModelAttribute("instructorMenuRuns")
    public List<CourseRun> instructorMenuRuns(HttpServletRequest request) {
        List<CourseRun> none = List.of();

        Authentication authentication = SecurityContextHolder.getContext().getAuthentication();
        if (authentication == null || !authentication.isAuthenticated()) {
            return none;
        }
        // Login uses the email address, so the principal name resolves to a user.
        User user = userRepository.findByEmail(authentication.getName()).orElse(null);
        if (user == null) {
            return none;
        }

        Matcher matcher = COURSE_PATH.matcher(request.getRequestURI());
        if (!matcher.matches()) {
            return none;
        }
        Course course = courseRepository.findBySlug(matcher.group(1)).orElse(null);
        if (course == null) {
            return none;
        }

        CourseUser cu = courseUserRepository.findByUserAndCourse(user, course).orElse(null);
        if (!user.isStaff() && (cu == null || !cu.isInstructor())) {
            return none;
        }

        return courseRunRepository.findByCourseWithInstructor(course).stream()
                .filter(run -> "active".equals(run.getStatus()))
                .filter(run -> run.getInstructor() != null && run.getInstructor().getId().equals(user.getId()))
                .sorted(Comparator.comparing(CourseRun::getStartDate))
                .toList();
    }
}
