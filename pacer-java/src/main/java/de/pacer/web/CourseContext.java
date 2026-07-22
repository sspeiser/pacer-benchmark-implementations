package de.pacer.web;

import de.pacer.domain.Course;
import de.pacer.domain.CourseUser;

/**
 * DTO for course context: the course, user's role, and pace.
 */
public record CourseContext(
        Course course,
        boolean isParticipant,
        boolean isInstructor,
        boolean isStaff,
        String pace
) {
    public static CourseContext from(Course course, CourseUser cu, boolean userIsStaff) {
        if (cu == null) {
            return new CourseContext(course, false, false, userIsStaff, "normal");
        }
        return new CourseContext(course, cu.isParticipant(), cu.isInstructor(), userIsStaff, cu.getPace());
    }

    public boolean canAccess() {
        return isParticipant || isInstructor || isStaff;
    }

    public boolean canInstruct() {
        return isInstructor || isStaff;
    }
}
