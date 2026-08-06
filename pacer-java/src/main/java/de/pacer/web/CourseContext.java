package de.pacer.web;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseUser;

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
        List<CourseRun> activeRuns
) {
    public static CourseContext from(Course course, CourseUser cu, boolean userIsStaff) {
        return from(course, cu, userIsStaff, null);
    }

    public static CourseContext from(Course course, CourseUser cu, boolean userIsStaff, List<CourseRun> activeRuns) {
        if (cu == null) {
            return new CourseContext(course, false, false, userIsStaff, "normal", activeRuns);
        }
        return new CourseContext(course, cu.isParticipant(), cu.isInstructor(), userIsStaff, cu.getPace(), activeRuns);
    }

    public boolean canAccess() {
        return isParticipant || isInstructor || isStaff;
    }

    public boolean canInstruct() {
        return isInstructor || isStaff;
    }
}
