package de.pacer.web.dto;

import de.pacer.domain.CourseLevel;
import de.pacer.domain.RunStatus;
import de.pacer.domain.StudyProgram;
import de.pacer.domain.User;
import java.time.LocalDate;

/**
 * DTO for displaying a course run in the list view.
 */
public record CourseRunRow(
        Long id,
        String title,
        LocalDate startDate,
        LocalDate endDate,
        int weeks,
        String excludedWeeks,
        RunStatus status,
        // Identity attributes (may be null/unset for "Needs review")
        String semester,
        StudyProgram studyProgram,
        CourseLevel courseLevel,
        User instructor,
        long enrollmentCount,
        long testDateCount) {

    public boolean hasSemester() { return semester != null && !semester.isBlank(); }

    public boolean hasStudyProgram() { return studyProgram != null; }

    public boolean hasCourseLevel() { return courseLevel != null; }

}
