package de.pacer.service;

import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.UserRepository;
import org.springframework.stereotype.Service;

import java.util.List;

/**
 * Data for the left-hand course navigation sidebar.
 *
 * <p>R1: the instructor section of the menu lists one entry per <em>Active</em>
 * course run the signed-in user is the assigned instructor of. The sidebar is
 * a shared fragment rendered by every course page, so this is exposed as a
 * bean that the fragment can call directly ({@code @menuService...} in
 * Thymeleaf) instead of threading the list through every controller.
 */
@Service
public class MenuService {

    private final UserRepository userRepository;
    private final CourseRunRepository courseRunRepository;

    public MenuService(UserRepository userRepository, CourseRunRepository courseRunRepository) {
        this.userRepository = userRepository;
        this.courseRunRepository = courseRunRepository;
    }

    /**
     * Active course runs the user identified by {@code email} is the assigned
     * instructor of. Returns an empty list for unknown users or anonymous
     * sessions (no email).
     */
    public List<CourseRun> instructorActiveRuns(String email) {
        if (email == null || email.isBlank()) return List.of();
        return userRepository.findByEmail(email)
                .map(user -> courseRunRepository.findByInstructorAndStatusOrderByStartDate(user, "active"))
                .orElse(List.of());
    }
}
