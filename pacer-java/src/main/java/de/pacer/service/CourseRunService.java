package de.pacer.service;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.CourseUserRepository;
import de.pacer.repository.UserRepository;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

@Service
public class CourseRunService {

    // Semester format: YYYY-SS or YYYY-WS (e.g., 2026-WS, 2025-SS)
    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");

    public enum StudyProgram {
        BIF("BIF"), BWI("BWI");

        private final String value;

        StudyProgram(String value) {
            this.value = value;
        }

        public String getValue() {
            return value;
        }

        public static boolean isValid(String value) {
            for (StudyProgram sp : values()) {
                if (sp.value.equals(value)) {
                    return true;
                }
            }
            return false;
        }
    }

    public enum CourseLevel {
        PRO1("PRO-1"), PRO2("PRO-2");

        private final String value;

        CourseLevel(String value) {
            this.value = value;
        }

        public String getValue() {
            return value;
        }

        public static boolean isValid(String value) {
            for (CourseLevel cl : values()) {
                if (cl.value.equals(value)) {
                    return true;
                }
            }
            return false;
        }
    }

    public enum Status {
        Active("Active"), Completed("Completed"), Demo("Demo");

        private final String value;

        Status(String value) {
            this.value = value;
        }

        public String getValue() {
            return value;
        }

        public static boolean isValid(String value) {
            for (Status s : values()) {
                if (s.value.equals(value)) {
                    return true;
                }
            }
            return false;
        }
    }

    private final CourseRunRepository courseRunRepository;
    private final CourseUserRepository courseUserRepository;
    private final UserRepository userRepository;

    public CourseRunService(CourseRunRepository courseRunRepository,
                            CourseUserRepository courseUserRepository,
                            UserRepository userRepository) {
        this.courseRunRepository = courseRunRepository;
        this.courseUserRepository = courseUserRepository;
        this.userRepository = userRepository;
    }

    @Transactional
    public CourseRun create(String title, String semester, String studyProgram,
                           String courseLevel, User instructor, String status,
                           LocalDate startDate, LocalDate endDate, int weeks,
                           List<Integer> excludedWeeks, int testDateCount) {

        // Validate semester format (unless Demo status)
        if (!CourseRun.STATUS_DEMO.equals(status)) {
            if (!isValidSemester(semester)) {
                throw new IllegalArgumentException("semester_invalid");
            }
        }

        CourseRun run = new CourseRun();
        run.setTitle(title);
        run.setSemester(semester);
        run.setStudyProgram(studyProgram);
        run.setCourseLevel(courseLevel);
        run.setInstructor(instructor);
        run.setStatus(status != null ? status : CourseRun.STATUS_ACTIVE);
        run.setStartDate(startDate);
        run.setEndDate(endDate);
        run.setWeeks(weeks);
        if (excludedWeeks != null && !excludedWeeks.isEmpty()) {
            run.setExcludedWeeks(excludedWeeks.toString().replace("[", "").replace("]", ""));
        } else {
            run.setExcludedWeeks("[]");
        }
        run.setTestDateCount(testDateCount > 0 ? testDateCount : 6);

        return courseRunRepository.save(run);
    }

    @Transactional
    public CourseRun update(Long id, String title, String semester, String studyProgram,
                           String courseLevel, User instructor, String status,
                           LocalDate startDate, LocalDate endDate, int weeks,
                           List<Integer> excludedWeeks, int testDateCount) {

        CourseRun run = courseRunRepository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("Course run not found"));

        // Validate semester format (unless Demo status)
        if (!CourseRun.STATUS_DEMO.equals(status)) {
            if (!isValidSemester(semester)) {
                throw new IllegalArgumentException("semester_invalid");
            }
        }

        run.setTitle(title);
        run.setSemester(semester);
        run.setStudyProgram(studyProgram);
        run.setCourseLevel(courseLevel);
        run.setInstructor(instructor);
        run.setStatus(status != null ? status : CourseRun.STATUS_ACTIVE);
        run.setStartDate(startDate);
        run.setEndDate(endDate);
        run.setWeeks(weeks);
        if (excludedWeeks != null && !excludedWeeks.isEmpty()) {
            run.setExcludedWeeks(excludedWeeks.toString().replace("[", "").replace("]", ""));
        } else {
            run.setExcludedWeeks("[]");
        }
        run.setTestDateCount(testDateCount > 0 ? testDateCount : 6);

        return courseRunRepository.save(run);
    }

    public boolean isValidSemester(String semester) {
        if (semester == null || semester.isBlank()) {
            return false;
        }
        return SEMESTER_PATTERN.matcher(semester).matches();
    }

    public List<CourseRun> listByCourse(Course course, String statusFilter) {
        if ("All".equals(statusFilter) || statusFilter == null) {
            return courseRunRepository.findAllByCourseOrderBySemesterDescStudyProgramAsc(course);
        }
        return courseRunRepository.findByCourseAndStatusOrderBySemesterDescStudyProgramAscCourseLevelAsc(
                course, statusFilter);
    }

    public List<User> findInstructorsForCourse(Course course) {
        // Find all staff users + course instructors
        List<User> result = new ArrayList<>();

        // Add all staff users
        for (User user : userRepository.findAll()) {
            if (user.isStaff()) {
                result.add(user);
            }
        }

        // Add course instructors that are not already in the list
        for (var cu : courseUserRepository.findInstructorsByCourse(course)) {
            User instructor = cu.getUser();
            boolean alreadyAdded = false;
            for (User u : result) {
                if (u.getId().equals(instructor.getId())) {
                    alreadyAdded = true;
                    break;
                }
            }
            if (!alreadyAdded) {
                result.add(instructor);
            }
        }

        return result;
    }
}
