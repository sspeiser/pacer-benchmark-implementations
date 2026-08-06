package de.pacer.config;

import de.pacer.domain.*;
import de.pacer.repository.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ModelAttribute;

import java.util.*;
import java.util.stream.Collectors;

@ControllerAdvice
public class NavigationAdvice {

    private final UserRepository userRepository;
    private final CourseRepository courseRepository;
    private final CourseRunRepository courseRunRepository;

    public NavigationAdvice(UserRepository userRepository, CourseRepository courseRepository, CourseRunRepository courseRunRepository) {
        this.userRepository = userRepository;
        this.courseRepository = courseRepository;
        this.courseRunRepository = courseRunRepository;
    }

    @ModelAttribute("myActiveRuns")
    public List<CourseRun> populateMyActiveRuns(@AuthenticationPrincipal UserDetails principal, 
                                                @org.springframework.web.bind.annotation.PathVariable(value = "slug", required = false) String slug) {
        if (principal == null || slug == null) return Collections.emptyList();

        User user = userRepository.findByEmail(principal.getUsername()).orElse(null);
        if (user == null) return Collections.emptyList();

        Course course = courseRepository.findBySlug(slug).orElse(null);
        if (course == null) return Collections.emptyList();

        return courseRunRepository.findByCourseWithInstructor(course).stream()
                .filter(r -> "active".equalsIgnoreCase(r.getStatus()))
                .filter(r -> r.getInstructor() != null && r.getInstructor().getId().equals(user.getId()))
                .sorted(Comparator.comparing(CourseRun::getStartDate))
                .collect(Collectors.toList());
    }
}
