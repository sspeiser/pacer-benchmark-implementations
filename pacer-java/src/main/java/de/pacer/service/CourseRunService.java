package de.pacer.service;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.UserRepository;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;
import java.util.regex.Pattern;

@Service
public class CourseRunService {

    private final CourseRunRepository courseRunRepository;
    private final UserRepository userRepository;
    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");

    public CourseRunService(CourseRunRepository courseRunRepository, UserRepository userRepository) {
        this.courseRunRepository = courseRunRepository;
        this.userRepository = userRepository;
    }

    @Transactional
    public CourseRun createCourseRun(Course course, String title, String semester, String studyProgram,
                                    String courseLevel, Long instructorId, String status,
                                    LocalDate startDate, LocalDate endDate, int weeks,
                                    String excludedWeeks, int testDateCount) throws ValidationException {
        validateSemesterFormat(semester, status);

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(semester);
        run.setStudyProgram(studyProgram);
        run.setCourseLevel(courseLevel);
        if (instructorId != null) {
            User instructor = userRepository.findById(instructorId)
                    .orElseThrow(() -> new ValidationException("Instructor not found"));
            run.setInstructor(instructor);
        }
        run.setStatus(status != null ? status : "Active");
        run.setStartDate(startDate);
        run.setEndDate(endDate);
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks != null ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount);
        run.setEnrollmentOpen(true);

        return courseRunRepository.save(run);
    }

    @Transactional
    public CourseRun updateCourseRun(CourseRun run, String title, String semester, String studyProgram,
                                    String courseLevel, Long instructorId, String status,
                                    LocalDate startDate, LocalDate endDate, int weeks,
                                    String excludedWeeks, int testDateCount) throws ValidationException {
        validateSemesterFormat(semester, status);

        run.setTitle(title);
        run.setSemester(semester);
        run.setStudyProgram(studyProgram);
        run.setCourseLevel(courseLevel);
        if (instructorId != null) {
            User instructor = userRepository.findById(instructorId)
                    .orElseThrow(() -> new ValidationException("Instructor not found"));
            run.setInstructor(instructor);
        } else {
            run.setInstructor(null);
        }
        run.setStatus(status);
        run.setStartDate(startDate);
        run.setEndDate(endDate);
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks != null ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount);

        return courseRunRepository.save(run);
    }

    public void validateSemesterFormat(String semester, String status) throws ValidationException {
        if (semester == null || semester.isBlank()) {
            return;
        }

        if ("Demo".equals(status)) {
            return;
        }

        if (!SEMESTER_PATTERN.matcher(semester).matches()) {
            throw new ValidationException("Semester must look like 2026-WS or 2026-SS.");
        }
    }

    public List<CourseRun> listCourseRuns(Course course, String statusFilter, User instructor) {
        if (statusFilter != null && !statusFilter.isEmpty() && !"all".equalsIgnoreCase(statusFilter)) {
            if (instructor != null) {
                // Filter by status and instructor
                List<CourseRun> runs = courseRunRepository.findByCourseAndStatusOrderBySemesterDescThenStudyProgramAscThenCourseLevelAsc(
                        course, statusFilter);
                return runs.stream()
                        .filter(r -> r.getInstructor() != null && r.getInstructor().getId().equals(instructor.getId()))
                        .toList();
            } else {
                return courseRunRepository.findByCourseAndStatusOrderBySemesterDescThenStudyProgramAscThenCourseLevelAsc(
                        course, statusFilter);
            }
        } else {
            if (instructor != null) {
                return courseRunRepository.findByCourseAndInstructorOrderBySemesterDescThenStudyProgramAscThenCourseLevelAsc(
                        course, instructor);
            } else {
                return courseRunRepository.findByCourseOrderBySemesterDescThenStudyProgramAscThenCourseLevelAsc(course);
            }
        }
    }

    public static class ValidationException extends Exception {
        public ValidationException(String message) {
            super(message);
        }
    }
}
