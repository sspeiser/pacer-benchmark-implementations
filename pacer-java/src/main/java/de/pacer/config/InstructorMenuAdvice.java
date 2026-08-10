package de.pacer.config;

import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.UserRepository;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.bind.annotation.PathVariable;

import java.util.List;

/**
 * Supplies the instructor menu's per-run entries: the Active course runs the
 * signed-in user is the assigned instructor of, one entry per run, each
 * labelled with the run's title and linking to the run's overview. The list is
 * attached to every model so the course sidebar can render it on any page.
 */
@ControllerAdvice
public class InstructorMenuAdvice {

    private final CourseRepository courseRepository;
    private final CourseRunRepository courseRunRepository;
    private final UserRepository userRepository;

    public InstructorMenuAdvice(CourseRepository courseRepository,
                                CourseRunRepository courseRunRepository,
                                UserRepository userRepository) {
        this.courseRepository = courseRepository;
        this.courseRunRepository = courseRunRepository;
        this.userRepository = userRepository;
    }

    @ModelAttribute("instructorRuns")
    public List<CourseRun> instructorRuns(@PathVariable(required = false) String slug,
                                          @AuthenticationPrincipal UserDetails principal) {
        if (slug == null || principal == null) {
            return List.of();
        }
        return courseRepository.findBySlug(slug)
                .map(course -> {
                    User user = userRepository.findByEmail(principal.getUsername()).orElse(null);
                    if (user == null) {
                        return List.<CourseRun>of();
                    }
                    return courseRunRepository.findByCourseForList(course).stream()
                            .filter(r -> "active".equals(r.getStatus()))
                            .filter(r -> r.getInstructor() != null && r.getInstructor().getId().equals(user.getId()))
                            .toList();
                })
                .orElse(List.of());
    }
}
