package de.pacer.service;

import de.pacer.domain.*;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.*;
import java.util.stream.Collectors;

@Service
public class CourseRunService {

    private final CourseRunRepository courseRunRepository;
    private final UserRepository userRepository;
    private final CourseUserRepository courseUserRepository;
    private final TestDateRepository testDateRepository;
    private final CourseRunEnrollmentRepository enrollmentRepository;

    public CourseRunService(CourseRunRepository courseRunRepository, UserRepository userRepository,
                            CourseUserRepository courseUserRepository, TestDateRepository testDateRepository,
                            CourseRunEnrollmentRepository enrollmentRepository) {
        this.courseRunRepository = courseRunRepository;
        this.userRepository = userRepository;
        this.courseUserRepository = courseUserRepository;
        this.testDateRepository = testDateRepository;
        this.enrollmentRepository = enrollmentRepository;
    }

    public List<CourseRun> listRuns(Course course, String statusFilter, String scopeFilter, User currentUser) {
        List<CourseRun> allRuns = courseRunRepository.findAll();

        List<CourseRun> courseRuns = allRuns.stream()
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .collect(Collectors.toList());

        if (statusFilter != null && !statusFilter.equalsIgnoreCase("all")) {
            courseRuns = courseRuns.stream()
                    .filter(r -> statusFilter.equalsIgnoreCase(r.getStatus()))
                    .collect(Collectors.toList());
        }

        if ("my-runs".equals(scopeFilter)) {
            courseRuns = courseRuns.stream()
                    .filter(r -> r.getInstructor() != null && r.getInstructor().getId().equals(currentUser.getId()))
                    .collect(Collectors.toList());
        }

        courseRuns.sort((a, b) -> {
            String s1 = a.getSemester();
            String s2 = b.getSemester();
            if (s1 == null && s2 == null) return 0;
            if (s1 == null) return 1;
            if (s2 == null) return -1;
            int cmp = s2.compareTo(s1);
            if (cmp != 0) return cmp;

            String p1 = a.getStudyProgram();
            String p2 = b.getStudyProgram();
            if (p1 == null && p2 == null) return 0;
            if (p1 == null) return 1;
            if (p2 == null) return -1;
            int cmpP = p1.compareTo(p2);
            if (cmpP != 0) return cmpP;

            String l1 = a.getCourseLevel();
            String l2 = b.getCourseLevel();
            if (l1 == null && l2 == null) return 0;
            if (l1 == null) return 1;
            if (l2 == null) return -1;
            return l1.compareTo(l2);
        });

        return courseRuns;
    }

    public List<User> getInstructorCandidates(Course course) {
        Set<User> candidates = new HashSet<>();
        candidates.addAll(userRepository.findAll().stream()
                .filter(User::isStaff)
                .collect(Collectors.toList()));
        List<CourseUser> instructors = courseUserRepository.findInstructorsByCourse(course);
        for (CourseUser cu : instructors) {
            candidates.add(cu.getUser());
        }
        return new ArrayList<>(candidates);
    }

    @Transactional
    public CourseRun createRun(Course course, CourseRun run) {
        run.setCourse(course);
        return courseRunRepository.save(run);
    }

    @Transactional
    public CourseRun updateRun(Long id, CourseRun updateData) {
        CourseRun existing = courseRunRepository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("Run not found"));

        existing.setTitle(updateData.getTitle());
        existing.setSemester(updateData.getSemester());
        existing.setStudyProgram(updateData.getStudyProgram());
        existing.setCourseLevel(updateData.getCourseLevel());
        existing.setInstructor(updateData.getInstructor());
        existing.setStatus(updateData.getStatus());
        existing.setStartDate(updateData.getStartDate());
        existing.setEndDate(updateData.getEndDate());
        existing.setWeeks(updateData.getWeeks());
        existing.setExcludedWeeks(updateData.getExcludedWeeks());
        existing.setTestDateCount(updateData.getTestDateCount());

        return courseRunRepository.save(existing);
    }

    public long countTestDates(CourseRun run) {
        return testDateRepository.countByCourseRun(run);
    }

    public long countEnrollments(CourseRun run) {
        return enrollmentRepository.countByCourseRun(run);
    }
}
