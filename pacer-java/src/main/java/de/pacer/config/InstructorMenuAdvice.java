package de.pacer.config;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.UserRepository;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ModelAttribute;

import java.util.List;

// Puts the signed-in user's Active runs (where they are the assigned instructor)
// on the model so the course sidebar can offer a direct entry to each one.
@ControllerAdvice
public class InstructorMenuAdvice {

    private final CourseRunRepository courseRunRepository;
    private final UserRepository userRepository;

    public InstructorMenuAdvice(CourseRunRepository courseRunRepository,
                                UserRepository userRepository) {
        this.courseRunRepository = courseRunRepository;
        this.userRepository = userRepository;
    }

    @ModelAttribute("myActiveRuns")
    public List<CourseRun> myActiveRuns() {
        var auth = SecurityContextHolder.getContext().getAuthentication();
        if (auth == null || !auth.isAuthenticated() || "anonymousUser".equals(auth.getPrincipal())) {
            return List.of();
        }
        return userRepository.findByEmail(auth.getName())
                .map(courseRunRepository::findActiveRunsByInstructor)
                .orElse(List.of());
    }
}
