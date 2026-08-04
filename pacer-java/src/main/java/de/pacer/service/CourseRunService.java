package de.pacer.service;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseUser;
import de.pacer.domain.User;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.CourseUserRepository;
import de.pacer.repository.UserRepository;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

@Service
public class CourseRunService {

    private final CourseRunRepository courseRunRepository;
    private final CourseUserRepository courseUserRepository;
    private final UserRepository userRepository;
    private final CourseRepository courseRepository;

    public CourseRunService(CourseRunRepository courseRunRepository,
                            CourseUserRepository courseUserRepository,
                            UserRepository userRepository,
                            CourseRepository courseRepository) {
        this.courseRunRepository = courseRunRepository;
        this.courseUserRepository = courseUserRepository;
        this.userRepository = userRepository;
        this.courseRepository = courseRepository;
    }

    public List<CourseRun> listByCourse(Course course, String statusFilter, boolean myRuns, User currentUser) {
        // Default: show every run of the course (All + All runs)
        if ((statusFilter == null || "all".equalsIgnoreCase(statusFilter)) && !myRuns) {
            return courseRunRepository.findByCourse(course);
        }

        List<CourseRun> allRuns = courseRunRepository.findByCourse(course);

        // Apply status filter
        if (statusFilter != null && !"all".equalsIgnoreCase(statusFilter)) {
            allRuns = courseRunRepository.findByCourseAndStatus(course, statusFilter.toLowerCase());
        }

        // Apply scope filter for "My runs"
        if (myRuns && currentUser != null) {
            return allRuns.stream()
                    .filter(run -> isAssignedInstructor(run, currentUser))
                    .toList();
        }

        return allRuns;
    }

    private boolean isAssignedInstructor(CourseRun run, User user) {
        if (run.getInstructor() == null) {
            return false;
        }
        return run.getInstructor().getId().equals(user.getId());
    }

    @Transactional
    public CourseRun create(Course course, String title, String semester, String studyProgram,
                            String courseLevel, User instructor, String status,
                            LocalDate startDate, LocalDate endDate, int weeks,
                            String excludedWeeks, int testDateCount) {

        validateSemester(semester, status);

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title);
        // Convert empty strings to null for optional fields
        run.setSemester(emptyToNull(semester));
        run.setStudyProgram(emptyToNull(studyProgram));
        run.setCourseLevel(emptyToNull(courseLevel));
        run.setInstructor(instructor);
        run.setStatus(status != null ? status.toLowerCase() : "active");
        run.setStartDate(startDate);
        run.setEndDate(endDate);
        run.setWeeks(weeks > 0 ? weeks : 12);
        run.setExcludedWeeks(excludedWeeks != null && !excludedWeeks.isEmpty() ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount > 0 ? testDateCount : 6);

        return courseRunRepository.save(run);
    }

    @Transactional
    public CourseRun update(Long id, String title, String semester, String studyProgram,
                            String courseLevel, User instructor, String status,
                            LocalDate startDate, LocalDate endDate, int weeks,
                            String excludedWeeks, int testDateCount) {

        validateSemester(semester, status);

        CourseRun run = courseRunRepository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("Course run not found"));

        run.setTitle(title);
        // Convert empty strings to null for optional fields
        run.setSemester(emptyToNull(semester));
        run.setStudyProgram(emptyToNull(studyProgram));
        run.setCourseLevel(emptyToNull(courseLevel));
        run.setInstructor(instructor);
        run.setStatus(status != null ? status.toLowerCase() : "active");
        run.setStartDate(startDate);
        run.setEndDate(endDate);
        run.setWeeks(weeks > 0 ? weeks : 12);
        run.setExcludedWeeks(excludedWeeks != null && !excludedWeeks.isEmpty() ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount > 0 ? testDateCount : 6);

        return courseRunRepository.save(run);
    }

    private String emptyToNull(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        return value;
    }

    public void validateSemester(String semester, String status) {
        if ("demo".equalsIgnoreCase(status)) {
            return; // Demo runs are exempt from semester format validation
        }

        if (semester == null || !semester.matches("^\\d{4}-(SS|WS)$")) {
            throw new IllegalArgumentException("Semester must look like 2026-WS or 2026-SS");
        }
    }

    /**
     * Returns candidates for the instructor select: every staff user together with
     * every instructor of the course (Requirement 6).
     */
    public List<User> getInstructorCandidates(Course course) {
        Set<User> candidates = new HashSet<>();

        // Add all staff users
        List<User> staffUsers = userRepository.findByIsStaffTrue();
        candidates.addAll(staffUsers);

        // Add course instructors (users who are instructors for this course)
        List<CourseUser> courseInstructors = courseUserRepository.findInstructorsByCourse(course);
        for (CourseUser cu : courseInstructors) {
            candidates.add(cu.getUser());
        }

        return new ArrayList<>(candidates);
    }

    public boolean needsReview(CourseRun run) {
        return run.getInstructor() == null ||
               run.getStudyProgram() == null ||
               run.getCourseLevel() == null;
    }
}
