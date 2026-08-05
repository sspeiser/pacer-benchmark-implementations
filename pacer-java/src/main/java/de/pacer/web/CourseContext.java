package de.pacer.web;

import de.pacer.domain.Course;
import de.pacer.domain.CourseUser;
import de.pacer.domain.CourseRun;
import java.util.List;

/**
 * DTO for course context: the course, user's role, and pace.
 */
public record CourseContext(
        Course course,
        boolean isParticipant,
        boolean isInstructor,
        boolean isStaff,
        String pace,
        List<CourseRun> activeInstructorRuns
) {
    public static CourseContext from(Course course, CourseUser cu, boolean userIsStaff) {
        if (cu == null) {
            return new CourseContext(course, false, false, userIsStaff, "normal", List.of());
        }
        return new CourseContext(course, cu.isParticipant(), cu.isInstructor(), userIsStaff, cu.getPace(), List.of());
    }

    public static CourseContext from(Course course, CourseUser cu, boolean userIsStaff, List<CourseRun> runs) {
        CourseContext context = from(course, cu, userIsStaff);
        return new CourseContext(course, context.isParticipant, context.isInstructor, context.isStaff, context.pace, runs);
    }

    public boolean canAccess() {
        return isParticipant || isInstructor || isStaff;
    }

    public boolean canInstruct() {
        return isInstructor || isStaff;
    }
}
