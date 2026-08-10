package de.pacer.web;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.UserRepository;
import org.springframework.stereotype.Component;

import java.util.List;

/**
 * Template helper for the instructor sidebar: the Active runs the signed-in
 * user is the assigned instructor of, each linked directly from the menu.
 * Called from base.html via {@code @instructorNav}.
 */
@Component("instructorNav")
public class InstructorNav {

    private final CourseRunRepository courseRunRepository;
    private final UserRepository userRepository;

    public InstructorNav(CourseRunRepository courseRunRepository, UserRepository userRepository) {
        this.courseRunRepository = courseRunRepository;
        this.userRepository = userRepository;
    }

    public List<CourseRun> activeRuns(Course course, String email) {
        if (course == null || email == null) return List.of();
        return userRepository.findByEmail(email)
                .map(user -> courseRunRepository.findActiveByCourseAndInstructor(course, user))
                .orElse(List.of());
    }
}
