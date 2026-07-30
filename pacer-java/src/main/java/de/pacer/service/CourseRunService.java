package de.pacer.service;

import de.pacer.domain.*;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.*;
import java.util.stream.Collectors;

@Service
public class CourseRunService {

    private final CourseRunRepository courseRunRepository;
    private final UserRepository userRepository;
    private final CourseUserRepository courseUserRepository;

    public CourseRunService(CourseRunRepository courseRunRepository, UserRepository userRepository, CourseUserRepository courseUserRepository) {
        this.courseRunRepository = courseRunRepository;
        this.userRepository = userRepository;
        this.courseUserRepository = courseUserRepository;
    }

    public List<CourseRun> listRuns(Course course, User currentUser, String statusFilter, String scopeFilter) {
        List<CourseRun> runs = courseRunRepository.findByCourse(course);

        // Filter by status
        if (statusFilter != null && !statusFilter.equalsIgnoreCase("all")) {
            CourseRunStatus filterStatus = CourseRunStatus.valueOf(statusFilter.toUpperCase());
            runs = runs.stream()
                    .filter(r -> r.getStatus() == filterStatus)
                    .collect(Collectors.toList());
        }

        // Filter by scope
        if ("my_runs".equalsIgnoreCase(scopeFilter)) {
            runs = runs.stream()
                .filter(r -> r.getInstructor() != null && r.getInstructor().getId().equals(currentUser.getId()))
                .collect(Collectors.toList());
        }

        // Sort order: semester DESC, study program ASC, course level ASC. Semester unset sorts last.
        runs.sort((a, b) -> {
            String sA = a.getSemester();
            String sB = b.getSemester();
            if (sA == null && sB == null) return 0;
            if (sA == null) return 1; // a sorts last
            if (sB == null) return -1; // b sorts last
            int cmp = sB.compareTo(sA); // DESC
            if (cmp != 0) return cmp;

            // Study program ASC
            String spA = a.getStudyProgram();
            String spB = b.getStudyProgram();
            if (spA == null && spB == null) return 0;
            if (spA == null) return 1;
            if (spB == null) return -1;
            int cmpSp = spA.compareTo(spB);
            if (cmpSp != 0) return cmpSp;

            // Course level ASC
            String clA = a.getCourseLevel();
            String clB = b.getCourseLevel();
            if (clA == null && clB == null) return 0;
            if (clA == null) return 1;
            if (clB == null) return -1;
            return clA.compareTo(clB);
        });

        return runs;
    }

    public List<User> getInstructorCandidates(Course course) {
        Set<User> candidates = new HashSet<>();
        candidates.addAll(userRepository.findByIsStaffTrue());
        List<CourseUser> instructors = courseUserRepository.findInstructorsByCourse(course);
        for (CourseUser cu : instructors) {
            candidates.add(cu.getUser());
        }
        return new ArrayList<>(candidates);
    }

    @Transactional
    public CourseRun createRun(Course course, CourseRun runRequest) {
        validateSemester(runRequest);
        runRequest.setCourse(course);
        return courseRunRepository.save(runRequest);
    }

    @Transactional
    public CourseRun updateRun(Long id, CourseRun updates) {
        CourseRun existing = courseRunRepository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("Course run not found"));

        validateSemester(updates);

        existing.setTitle(updates.getTitle());
        existing.setSemester(updates.getSemester());
        existing.setStudyProgram(updates.getStudyProgram());
        existing.setCourseLevel(updates.getCourseLevel());
        existing.setInstructor(updates.getInstructor());
        existing.setStatus(updates.getStatus());
        existing.setStartDate(updates.getStartDate());
        existing.setEndDate(updates.getEndDate());
        existing.setWeeks(updates.getWeeks());
        existing.setExcludedWeeks(updates.getExcludedWeeks());
        existing.setTestDateCount(updates.getTestDateCount());

        return courseRunRepository.save(existing);
    }

    private void validateSemester(CourseRun run) {
        if (run.getStatus() == CourseRunStatus.DEMO) return;
        String semester = run.getSemester();
        if (semester == null || !semester.matches("^\\d{4}-(SS|WS)$")) {
            throw new IllegalArgumentException("Semester must look like 2026-WS or 2026-SS.");
        }
    }
}
