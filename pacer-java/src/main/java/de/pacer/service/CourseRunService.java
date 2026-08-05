package de.pacer.service;

import de.pacer.domain.*;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.*;
import java.util.stream.Collectors;
import java.util.stream.Stream;

@Service
public class CourseRunService {

    private final CourseRunRepository courseRunRepository;
    private final CourseRepository courseRepository;
    private final UserRepository userRepository;
    private final CourseUserRepository courseUserRepository;
    private final CourseRunEnrollmentRepository enrollmentRepository;
    private final TestDateRepository testDateRepository;

    public CourseRunService(CourseRunRepository courseRunRepository, 
                            CourseRepository courseRepository, 
                            UserRepository userRepository,
                            CourseUserRepository courseUserRepository,
                            CourseRunEnrollmentRepository enrollmentRepository,
                            TestDateRepository testDateRepository) {
        this.courseRunRepository = courseRunRepository;
        this.courseRepository = courseRepository;
        this.userRepository = userRepository;
        this.courseUserRepository = courseUserRepository;
        this.enrollmentRepository = enrollmentRepository;
        this.testDateRepository = testDateRepository;
    }

    @Transactional(readOnly = true)
    public List<CourseRun> findRunsForCourse(String slug, String statusFilter, String scope, String currentUserId) {
        Course course = courseRepository.findBySlug(slug)
                .orElseThrow(() -> new IllegalArgumentException("Course not found"));

        List<CourseRun> runs = courseRunRepository.findAll(); // For simplicity in small dataset, filter in memory or with custom query
        
        // Filter by course
        Stream<CourseRun> stream = runs.stream().filter(r -> r.getCourse().getId().equals(course.getId()));

        // Filter by status
        if (statusFilter != null && !statusFilter.equalsIgnoreCase("all")) {
            stream = stream.filter(r -> r.getStatus().equalsIgnoreCase(statusFilter));
        }

        // Filter by scope (My runs)
        if ("my-runs".equalsIgnoreCase(scope)) {
            stream = stream.filter(r -> r.getInstructor() != null && 
                                      r.getInstructor().getEmail().equals(currentUserId));
        }

        List<CourseRun> result = stream.collect(Collectors.toList());

        // Sort order: semester descending, then study program ascending, then course level ascending
        result.sort((a, b) -> {
            String sA = a.getSemester();
            String sB = b.getSemester();
            if (sA == null && sB == null) return 0;
            if (sA == null) return 1; // Unset sorts last
            if (sB == null) return -1;
            int cmp = sB.compareTo(sA);
            if (cmp != 0) return cmp;

            String pA = a.getStudyProgram();
            String pB = b.getStudyProgram();
            if (pA == null && pB == null) return 0;
            if (pA == null) return 1;
            if (pB == null) return -1;
            cmp = pA.compareTo(pB);
            if (cmp != 0) return cmp;

            String lA = a.getCourseLevel();
            String lB = b.getCourseLevel();
            if (lA == null && lB == null) return 0;
            if (lA == null) return 1;
            if (lB == null) return -1;
            return lA.compareTo(lB);
        });

        return result;
    }

    @Transactional
    public CourseRun createRun(String slug, CourseRun run) {
        Course course = courseRepository.findBySlug(slug)
                .orElseThrow(() -> new IllegalArgumentException("Course not found"));
        run.setCourse(course);
        return courseRunRepository.save(run);
    }

    @Transactional
    public CourseRun updateRun(Long id, CourseRun updates) {
        CourseRun existing = courseRunRepository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("Run not found"));
        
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

    @Transactional(readOnly = true)
    public List<User> getInstructorCandidates(String slug) {
        Course course = courseRepository.findBySlug(slug)
                .orElseThrow(() -> new IllegalArgumentException("Course not found"));
        
        List<User> staff = userRepository.findAllByIsStaffTrue();
        
        List<CourseUser> cuInstructors = courseUserRepository.findInstructorsByCourse(course);
        List<User> courseInstructors = cuInstructors.stream().map(CourseUser::getUser).collect(Collectors.toList());
        
        Set<User> candidates = new HashSet<>(staff);
        candidates.addAll(courseInstructors);
        
        return new ArrayList<>(candidates);
    }

    @Transactional(readOnly = true)
    public long countEnrolled(CourseRun run) {
        return enrollmentRepository.countByCourseRun(run);
    }

    @Transactional(readOnly = true)
    public int countTestDates(CourseRun run) {
        return (int) testDateRepository.countByCourseRun(run);
    }
}
