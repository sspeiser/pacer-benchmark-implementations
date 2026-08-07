package de.pacer.service;

import de.pacer.domain.*;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.ui.Model;

import java.util.*;
import java.util.stream.Collectors;

/**
 * Service for loading test results page data in a separate transaction
 * to avoid interfering with managed entity state in controllers.
 */
@Service
public class TestResultsService {

    private final CourseRepository courseRepository;
    private final TestRepository testRepository;
    private final CourseUserRepository courseUserRepository;
    private final TestRegistrationRepository testRegistrationRepository;

    public TestResultsService(CourseRepository courseRepository,
                              TestRepository testRepository,
                              CourseUserRepository courseUserRepository,
                              TestRegistrationRepository testRegistrationRepository) {
        this.courseRepository = courseRepository;
        this.testRepository = testRepository;
        this.courseUserRepository = courseUserRepository;
        this.testRegistrationRepository = testRegistrationRepository;
    }

    /** Loads extra data for the test results page in a separate transaction with no shared entity state. */
    @Transactional(readOnly = true)
    public void loadExtraDataForPage(Long courseId, List<Long> registrationIds, Model model) {
        Course course = courseRepository.findById(courseId).orElseThrow();

        // All course tests ordered by running number
        List<Test> allTests = testRepository.findByCourseOrderByRunningNumber(course);

        // Load registered user IDs for this test date
        Set<Long> registeredUserIds = testRegistrationRepository.findAllById(registrationIds).stream()
                .map(r -> r.getUser().getId())
                .collect(Collectors.toSet());

        // Participants who are NOT yet registered on this test date (for the "add" dropdown)
        List<CourseUser> allParticipants = courseUserRepository.findParticipantsByCourse(course);
        List<CourseUser> unregisteredParticipants = allParticipants.stream()
                .filter(cu -> !registeredUserIds.contains(cu.getUser().getId()))
                .toList();

        model.addAttribute("allTests", allTests);
        model.addAttribute("unregisteredParticipants", unregisteredParticipants);
        // nextNotYetPassed maps are computed lazily in POST handlers to avoid entity session interference
        model.addAttribute("nextNotYetPassedByUserId", Collections.emptyMap());
        model.addAttribute("nextNotYetPassedByIdStr", Collections.emptyMap());
    }

    /** Finds the next not-yet-passed test for a user, called from POST handlers. */
    @Transactional(readOnly = true)
    public Optional<Test> findNextNotYetPassedTest(Long userId, Long courseId) {
        return testRepository.findNextNotYetPassedTestIdByUserAndCourse(userId, courseId)
                .flatMap(testRepository::findById);
    }
}
