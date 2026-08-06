package de.pacer.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;

import java.time.*;
import java.time.temporal.TemporalAdjusters;
import java.util.*;
import java.util.stream.Collectors;

@Service
public class ProgressService {

    public static final ZoneId BERLIN = ZoneId.of("Europe/Berlin");

    private final ObjectMapper objectMapper;
    private final UnitRepository unitRepository;
    private final UnitProgressRepository unitProgressRepository;
    private final LearningGoalRepository learningGoalRepository;
    private final LearningGoalProgressRepository learningGoalProgressRepository;
    private final TestRepository testRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
    private final CourseRunRepository courseRunRepository;
    private final CourseRunEnrollmentRepository courseRunEnrollmentRepository;

    public ProgressService(ObjectMapper objectMapper,
                           UnitRepository unitRepository,
                           UnitProgressRepository unitProgressRepository,
                           LearningGoalRepository learningGoalRepository,
                           LearningGoalProgressRepository learningGoalProgressRepository,
                           TestRepository testRepository,
                           TestRegistrationRepository testRegistrationRepository,
                           TestResultRepository testResultRepository,
                           CourseRunRepository courseRunRepository,
                           CourseRunEnrollmentRepository courseRunEnrollmentRepository) {
        this.objectMapper = objectMapper;
        this.unitRepository = unitRepository;
        this.unitProgressRepository = unitProgressRepository;
        this.learningGoalRepository = learningGoalRepository;
        this.learningGoalProgressRepository = learningGoalProgressRepository;
        this.testRepository = testRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.testResultRepository = testResultRepository;
        this.courseRunRepository = courseRunRepository;
        this.courseRunEnrollmentRepository = courseRunEnrollmentRepository;
    }

    // =========================================================================
    // Schedule building
    // =========================================================================

    /**
     * Returns a map of unit ID -> due datetime, based on the user's pace and their
     * actually-enrolled course runs (in enrollment order). If the user hasn't enrolled
     * in as many runs as their pace requires yet, "phantom weeks" (sized after the
     * first enrolled run) extend the projected schedule so due weeks beyond the real
     * runs are left undated rather than snapping to the last known week.
     */
    public Map<Long, LocalDateTime> buildUnitSchedule(Course course, String pace, User user) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        if (units.isEmpty()) return Map.of();

        List<CourseRun> enrolledRuns = loadEnrolledRuns(user, course);
        int numRequired = paceCourseRunCount(course, pace);
        if (enrolledRuns.size() > numRequired) {
            enrolledRuns = enrolledRuns.subList(0, numRequired);
        }
        if (enrolledRuns.isEmpty()) return Map.of();

        Map<Integer, LocalDate> weekToDate = buildWeekToDateMap(enrolledRuns);
        int realWeeks = weekToDate.size();
        int phantomWeeks = 0;
        if (enrolledRuns.size() < numRequired) {
            int missingRuns = numRequired - enrolledRuns.size();
            CourseRun first = enrolledRuns.get(0);
            int effectiveWeeksOfFirstRun = first.getWeeks() - parseExcludedWeeks(first.getExcludedWeeks()).size();
            phantomWeeks = missingRuns * effectiveWeeksOfFirstRun;
        }
        int projectedTotalWeeks = realWeeks + phantomWeeks;
        if (projectedTotalWeeks == 0) return Map.of();

        int N = units.size();
        Map<Long, LocalDateTime> schedule = new LinkedHashMap<>();
        for (int i = 0; i < N; i++) {
            int dueWeek = computeDueWeek(i, N, projectedTotalWeeks, pace);
            LocalDate weekEnd = weekToDate.get(dueWeek);
            if (weekEnd != null) {
                schedule.put(units.get(i).getId(), weekEnd.atTime(23, 59, 59).atZone(BERLIN).toLocalDateTime());
            }
        }
        return schedule;
    }

    /**
     * Returns a map of test ID -> due datetime.
     * Tests are placed after their afterUnit's due date (or the last real week if no afterUnit).
     */
    public Map<Long, LocalDateTime> buildTestSchedule(Course course, String pace, User user) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        if (tests.isEmpty()) return Map.of();

        Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);

        List<CourseRun> enrolledRuns = loadEnrolledRuns(user, course);
        int numRequired = paceCourseRunCount(course, pace);
        if (enrolledRuns.size() > numRequired) {
            enrolledRuns = enrolledRuns.subList(0, numRequired);
        }
        Map<Integer, LocalDate> weekToDate = buildWeekToDateMap(enrolledRuns);
        LocalDateTime lastDate = weekToDate.isEmpty()
                ? LocalDateTime.now()
                : weekToDate.get(weekToDate.size()).atTime(23, 59, 59).atZone(BERLIN).toLocalDateTime();

        Map<Long, LocalDateTime> schedule = new LinkedHashMap<>();
        for (Test test : tests) {
            LocalDateTime due;
            if (test.getAfterUnit() != null) {
                due = unitSchedule.getOrDefault(test.getAfterUnit().getId(), lastDate);
            } else {
                due = lastDate;
            }
            schedule.put(test.getId(), due);
        }
        return schedule;
    }

    private List<CourseRun> loadEnrolledRuns(User user, Course course) {
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId());
        return enrollments.stream()
                .sorted(Comparator.comparingInt(CourseRunEnrollment::getSequence))
                .map(CourseRunEnrollment::getCourseRun)
                .toList();
    }

    // Sprint/normal: floor(i * T / N) + 1. Marathon: ceil((i+1) * T / N). See AGENTS.md
    // "Domain: Scheduling Algorithm". Both forms are 1-indexed, matching buildWeekToDateMap.
    private int computeDueWeek(int i, int N, int T, String pace) {
        return "marathon".equals(pace)
                ? (int) Math.ceil((double) (i + 1) * T / N)
                : (int) Math.floor((double) i * T / N) + 1;
    }

    private int paceCourseRunCount(Course course, String pace) {
        return switch (pace) {
            case "sprint" -> course.getSprintCourseRuns();
            case "marathon" -> course.getMarathonCourseRuns();
            default -> course.getNormalCourseRuns();
        };
    }

    // Maps 1-indexed overall week number -> the Sunday date of that week, across runs
    // in the given order (skipping excluded weeks).
    private Map<Integer, LocalDate> buildWeekToDateMap(List<CourseRun> runs) {
        Map<Integer, LocalDate> weekToDate = new LinkedHashMap<>();
        int overallWeek = 0;
        for (CourseRun run : runs) {
            Set<Integer> excluded = parseExcludedWeeks(run.getExcludedWeeks());
            LocalDate firstSunday = run.getStartDate().with(TemporalAdjusters.nextOrSame(DayOfWeek.SUNDAY));
            for (int weekNum = 1; weekNum <= run.getWeeks(); weekNum++) {
                if (excluded.contains(weekNum)) continue;
                overallWeek++;
                weekToDate.put(overallWeek, firstSunday.plusWeeks(weekNum - 1));
            }
        }
        return weekToDate;
    }

    private Set<Integer> parseExcludedWeeks(String json) {
        if (json == null || json.isBlank() || json.equals("[]")) return Set.of();
        try {
            List<Integer> list = objectMapper.readValue(json, new TypeReference<>() {});
            return new HashSet<>(list);
        } catch (Exception e) {
            return Set.of();
        }
    }

    // =========================================================================
    // Status calculation
    // =========================================================================

    public enum UnitStatus {
        NOT_STARTED, IN_PROGRESS, BEHIND, COMPLETED, OVERDUE;

        public String cssClass() {
            return switch (this) {
                case NOT_STARTED -> "grey";
                case IN_PROGRESS -> "blue";
                case BEHIND -> "yellow";
                case COMPLETED -> "green";
                case OVERDUE -> "red";
            };
        }

        public String label() {
            return switch (this) {
                case NOT_STARTED -> "Not yet due";
                case IN_PROGRESS -> "In progress";
                case BEHIND -> "Behind";
                case COMPLETED -> "Completed";
                case OVERDUE -> "Overdue";
            };
        }
    }

    public enum TestStatus {
        NOT_REGISTERED, REGISTERED, PASSED, FAILED, OVERDUE;

        public String cssClass() {
            return switch (this) {
                case NOT_REGISTERED -> "grey";
                case REGISTERED -> "pending";
                case PASSED -> "passed";
                case FAILED, OVERDUE -> "red";
            };
        }

        public String label() {
            return switch (this) {
                case NOT_REGISTERED -> "Not yet due";
                case REGISTERED -> "Registered";
                case PASSED -> "Passed";
                case FAILED -> "Failed";
                case OVERDUE -> "Overdue";
            };
        }
    }

    // Due date passed, started but not finished -> BEHIND (yellow); due date passed,
    // never started -> OVERDUE (red); see AGENTS.md "Domain: Unit States".
    public UnitStatus calculateUnitStatus(UnitProgress progress, LocalDateTime dueDate, LocalDateTime now) {
        boolean overdue = dueDate != null && now.isAfter(dueDate);
        if (progress == null || progress.getStartedAt() == null) {
            return overdue ? UnitStatus.OVERDUE : UnitStatus.NOT_STARTED;
        }
        if (progress.getFinishedAt() != null) return UnitStatus.COMPLETED;
        return overdue ? UnitStatus.BEHIND : UnitStatus.IN_PROGRESS;
    }

    public TestStatus calculateTestStatus(TestRegistration registration, TestResult result, LocalDateTime dueDate, LocalDateTime now) {
        if (registration == null) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        // Registration exists - check for result
        if (result != null) {
            // If passed is explicitly set, respect it (for PASSED case)
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            
            // For FAILED: must have BOTH attended AND failing result per Requirement 1
            if (Boolean.FALSE.equals(result.getPassed()) && result.isAttended()) {
                return TestStatus.FAILED;
            }
            
            // If passed=false but NOT attended (absent), treat as "not taken" per Requirement 2
            // Before due date → Not yet due, After due date → Overdue
            if (!result.isAttended()) {
                boolean overdue = dueDate != null && now.isAfter(dueDate);
                return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
            }
        }
        // No pass/fail decision recorded yet, or result exists but no passed value → Pending grade
        return TestStatus.REGISTERED;
    }
    // =========================================================================
    // Instructor overview
    // =========================================================================

    // On track (default) / Behind (2+ units overdue OR 1+ test overdue) / At risk
    // (4+ units overdue OR 2+ tests overdue) — see AGENTS.md "Participant Overview Status".
    public enum ParticipantStatus {
        GREEN, YELLOW, RED;

        public String cssClass() {
            return name().toLowerCase();
        }

        public String label() {
            return switch (this) {
                case GREEN -> "On track";
                case YELLOW -> "Behind";
                case RED -> "At risk";
            };
        }
    }

    public record ParticipantOverviewRow(
            User user,
            String pace,
            int courseRunCount,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int goalsAchieved,
            int totalGoals,
            int testsRegistered,
            int testsPassed,
            int testFailures,
            Integer openFailures,
            String daysSinceLastAttended,
            boolean registeredAhead,
            ParticipantStatus status
    ) {}

    public List<ParticipantOverviewRow> getInstructorOverview(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();

        // Precompute goal counts per unit
        int totalGoals = 0;
        Map<Long, Integer> goalCountByUnit = new HashMap<>();
        for (Unit unit : units) {
            int count = learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
            goalCountByUnit.put(unit.getId(), count);
            totalGoals += count;
        }

        List<ParticipantOverviewRow> rows = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            // A staff-role user never appears on any overview (Requirement 6).
            if (user.isStaff()) continue;
            String pace = cu.getPace();

            // Number of non-Demo runs the participant is enrolled in (Requirement 5 & 6);
            // reads the same regardless of which run's overview is open.
            int courseRunCount = 0;
            for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId())) {
                if (!"demo".equalsIgnoreCase(e.getCourseRun().getStatus())) courseRunCount++;
            }

            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            int started = 0, completed = 0;
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getStartedAt() != null) started++;
                if (up.getFinishedAt() != null) completed++;
            }

            List<LearningGoalProgress> goalProgresses = learningGoalProgressRepository.findByUserAndCourseId(user, course.getId());
            int goalsAchieved = goalProgresses.size();

            // Aggregate test results by test number across every non-Demo run the
            // participant is enrolled in (Requirements 2, 3 & 6). A test number counts
            // as passed if any run's result for it is a pass; as failed if a run failed
            // it and none passed. A representative registration/result per test number
            // (preferring a passing one) drives the next-test and overdue logic.
            List<TestRegistration> registrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());

            // For computing "registered ahead" - need to check test dates
            boolean registeredAhead = false;
            for (TestRegistration tr : registrations) {
                TestDate td = tr.getTestDate();
                if (td != null && td.getScheduledAt() != null && td.getScheduledAt().isAfter(now)) {
                    registeredAhead = true;
                    break;
                }
            }

            // For computing "days since last attended" - find most recent attended test result
            LocalDateTime lastAttendedAt = null;
            for (TestRegistration tr : registrations) {
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (result != null && result.isAttended() && result.getRecordedAt() != null) {
                    if (lastAttendedAt == null || result.getRecordedAt().isAfter(lastAttendedAt)) {
                        lastAttendedAt = result.getRecordedAt();
                    }
                }
            }

            Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
            Map<Long, TestResult> resultByTestId = new HashMap<>();
            Set<Long> registeredTestIds = new HashSet<>();
            Set<Long> passedTestIds = new HashSet<>();

            // Count total failed sittings (attended AND failed)
            int totalFailedSittings = 0;

            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                registeredTestIds.add(testId);
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);

                // A test is "passed" only if attended AND passed=true per spec
                boolean thisPassed = result != null && Boolean.TRUE.equals(result.getPassed()) && result.isAttended();
                if (thisPassed) {
                    passedTestIds.add(testId);
                } else if (result != null && Boolean.FALSE.equals(result.getPassed()) && result.isAttended()) {
                    // Count this as a failed sitting for total count
                    totalFailedSittings++;
                }

                TestResult existing = resultByTestId.get(testId);
                boolean existingPassed = existing != null && Boolean.TRUE.equals(existing.getPassed()) && existing.isAttended();
                if (!registrationByTestId.containsKey(testId) || (thisPassed && !existingPassed)) {
                    registrationByTestId.put(testId, tr);
                    resultByTestId.put(testId, result);
                }
            }

            // Find the next test (first not yet passed) and count open failures for it
            Test nextTest = null;
            Integer openFailuresForNextTest = null;

            // Count failed sittings specifically for the next test
            List<Test> testsOrdered = testRepository.findByCourseOrderByRunningNumber(course);
            for (Test test : testsOrdered) {
                if (!passedTestIds.contains(test.getId())) {
                    nextTest = test;
                    break;
                }
            }

            // Count open failures: failed sittings of the next test
            if (nextTest != null) {
                Long nextTestId = nextTest.getId();
                int count = 0;
                for (TestRegistration tr : registrations) {
                    if (tr.getTest().getId().equals(nextTestId)) {
                        TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                        if (result != null && Boolean.FALSE.equals(result.getPassed()) && result.isAttended()) {
                            count++;
                        }
                    }
                }
                openFailuresForNextTest = count;
            }

            // Days since last attended - format as whole days or placeholder
            String daysSinceLastAttended;
            if (lastAttendedAt != null) {
                long days = java.time.temporal.ChronoUnit.DAYS.between(
                        lastAttendedAt.toLocalDate(), now.toLocalDate());
                daysSinceLastAttended = String.valueOf(days);
            } else {
                daysSinceLastAttended = "—"; // placeholder for never attended
            }

            int registered = registeredTestIds.size();
            int passed = passedTestIds.size();

            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                TestRegistration reg = registrationByTestId.get(test.getId());
                TestResult result = resultByTestId.get(test.getId());
                TestStatus status = calculateTestStatus(reg, result, testSchedule.get(test.getId()), now);
                if (status == TestStatus.OVERDUE) testsOverdue++;
            }

            ParticipantStatus overall;
            if (unitsOverdue >= 4 || testsOverdue >= 2) {
                overall = ParticipantStatus.RED;
            } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
                overall = ParticipantStatus.YELLOW;
            } else {
                overall = ParticipantStatus.GREEN;
            }

            rows.add(new ParticipantOverviewRow(user, pace, courseRunCount, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, totalFailedSittings, openFailuresForNextTest,
                    daysSinceLastAttended, registeredAhead, overall));
        }
        return rows;
    }

    // =========================================================================
    // Next not-yet-passed test calculation
    // =========================================================================

    /**
     * Returns the next not-yet-passed test for a user in a course. A passing result is one
     * where the participant attended and was graded as having passed. If the participant has
     * a passing result for every test, returns null.
     */
    public Test getNextNotYetPassedTest(Course course, User user) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        if (tests.isEmpty()) return null;

        // Get all registrations and results for this user in this course (excluding Demo runs)
        List<TestRegistration> registrations = 
                testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
        
        Set<Long> passedTestIds = new HashSet<>();
        for (TestRegistration tr : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            // A passing result requires attended AND passed=true
            if (result != null && Boolean.TRUE.equals(result.getPassed()) && result.isAttended()) {
                passedTestIds.add(tr.getTest().getId());
            }
        }

        // Find the first test that hasn't been passed
        for (Test test : tests) {
            if (!passedTestIds.contains(test.getId())) {
                return test;
            }
        }
        return null; // All tests have been passed
    }

    /**
     * Summary row for next-test distribution in course run overview.
     */
    public record NextTestSummaryRow(
            Test test,
            int upNext,
            int secondOrLaterTry
    ) {}

    /**
     * Computes the next-test summary for a course run's participants.
     * Shows how many participants have each test as their next test, and how many of those
     * are on a second-or-later try (have at least one failed sitting of that test).
     */
    public List<NextTestSummaryRow> getNextTestSummary(Course course, List<User> runParticipants) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);

        // Pre-compute for each participant: their next test and whether they have failed it
        Map<Long, Long> nextTestByParticipantId = new HashMap<>(); // userId -> testId
        Map<Long, Set<Long>> failedTestsByUser = new HashMap<>();  // userId -> set of testIds they've failed

        for (User user : runParticipants) {
            if (user.isStaff()) continue;

            List<TestRegistration> registrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());

            Set<Long> passedTestIds = new HashSet<>();
            Map<Long, TestResult> resultByTestId = new HashMap<>();

            // Track which tests this user has failed (attended AND got failing result)
            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (result != null && Boolean.TRUE.equals(result.getPassed()) && result.isAttended()) {
                    passedTestIds.add(testId);
                } else if (result != null && Boolean.FALSE.equals(result.getPassed()) && result.isAttended()) {
                    // Track failed sitting for this test
                    Set<Long> failedSet = failedTestsByUser.computeIfAbsent(user.getId(), k -> new HashSet<>());
                    failedSet.add(testId);
                }
            }

            // Find next test (first not yet passed)
            Test nextTest = null;
            for (Test test : tests) {
                if (!passedTestIds.contains(test.getId())) {
                    nextTest = test;
                    break;
                }
            }

            if (nextTest != null) {
                nextTestByParticipantId.put(user.getId(), nextTest.getId());
            }
        }

        // Build summary rows - one per test
        List<NextTestSummaryRow> summaries = new ArrayList<>();
        for (Test test : tests) {
            Long testId = test.getId();

            // Count participants who have this as their next test
            long upNextCount = nextTestByParticipantId.entrySet().stream()
                    .filter(e -> e.getValue().equals(testId))
                    .count();

            // Of those, count how many have at least one failed sitting of this test
            Set<Long> usersWithNextTest = new HashSet<>();
            for (Map.Entry<Long, Long> entry : nextTestByParticipantId.entrySet()) {
                if (entry.getValue().equals(testId)) {
                    usersWithNextTest.add(entry.getKey());
                }
            }

            long secondOrLaterCount = 0;
            for (Long userId : usersWithNextTest) {
                Set<Long> failedTests = failedTestsByUser.get(userId);
                if (failedTests != null && failedTests.contains(testId)) {
                    secondOrLaterCount++;
                }
            }

            summaries.add(new NextTestSummaryRow(test, (int) upNextCount, (int) secondOrLaterCount));
        }

        return summaries;
    }
}
