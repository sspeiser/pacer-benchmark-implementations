package de.pacer.config;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import de.pacer.repository.CourseRunRepository;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.stereotype.Component;
import org.springframework.web.servlet.HandlerInterceptor;
import org.springframework.web.servlet.ModelAndView;

import java.util.List;

/**
 * Adds the per-run menu entries for the instructor section of the course
 * sidebar: one entry per Active run the signed-in user is the assigned
 * instructor of, in start-date order.
 */
@Component
public class CourseMenuInterceptor implements HandlerInterceptor {

    private final CourseRunRepository courseRunRepository;

    public CourseMenuInterceptor(CourseRunRepository courseRunRepository) {
        this.courseRunRepository = courseRunRepository;
    }

    @Override
    public void postHandle(HttpServletRequest request, HttpServletResponse response,
                           Object handler, ModelAndView modelAndView) {
        if (modelAndView == null) {
            return;
        }
        Object courseObj = modelAndView.getModel().get("course");
        Object userObj = modelAndView.getModel().get("currentUser");
        if (!(courseObj instanceof Course course) || !(userObj instanceof User user)) {
            return;
        }
        List<CourseRun> runs = courseRunRepository.findByCourseOrderByStartDate(course).stream()
                .filter(r -> "active".equals(r.getStatus()))
                .filter(r -> r.getInstructor() != null
                        && r.getInstructor().getId().equals(user.getId()))
                .toList();
        modelAndView.addObject("menuRuns", runs);
    }
}
