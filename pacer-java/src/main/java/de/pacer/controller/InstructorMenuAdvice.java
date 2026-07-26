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

import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Exposes {@code instructorMenuRuns} to every course page so the shared sidebar
 * fragment can render a direct menu entry per Active run the signed-in user is the
 * assigned instructor of. Derives the course from the request path's slug rather
 * than requiring each controller to populate the model.
 */
@ControllerAdvice
public class InstructorMenuAdvice {

    private static final Pattern COURSE_SLUG = Pattern.compile("^/courses/([^/]+)");

    private final CourseRepository courseRepository;
    private final UserRepository userRepository;
    private final CourseRunRepository courseRunRepository;

    public InstructorMenuAdvice(CourseRepository courseRepository,
                                UserRepository userRepository,
                                CourseRunRepository courseRunRepository) {
        this.courseRepository = courseRepository;
        this.userRepository = userRepository;
        this.courseRunRepository = courseRunRepository;
    }

    @ModelAttribute
    public void addInstructorMenu(Model model,
                                  @AuthenticationPrincipal UserDetails principal,
                                  HttpServletRequest request) {
        if (principal == null) return;
        Matcher m = COURSE_SLUG.matcher(request.getRequestURI());
        if (!m.find()) return;
        String slug = m.group(1);

        Course course = courseRepository.findBySlug(slug).orElse(null);
        if (course == null) return;
        User user = userRepository.findByEmail(principal.getUsername()).orElse(null);
        if (user == null) return;

        List<CourseRun> runs = courseRunRepository.findActiveByCourseAndInstructor(course, user);
        model.addAttribute("instructorMenuRuns", runs);
    }
}
