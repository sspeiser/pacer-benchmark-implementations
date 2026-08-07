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
    private final UserRepository userRepository;

    public ProgressService(ObjectMapper objectMapper,
                           UnitRepository unitRepository,
                           UnitProgressRepository unitProgressRepository,
                           LearningGoalRepository learningGoalRepository,
                           LearningGoalProgressRepository learningGoalProgressRepository,
                           TestRepository testRepository,
                           TestRegistrationRepository testRegistrationRepository,
                           TestResultRepository testResultRepository,
                           CourseRunRepository courseRunRepository,
                           CourseRunEnrollmentRepository courseRunEnrollmentRepository,
                           UserRepository userRepository) {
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
        this.userRepository = userRepository;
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
        boolean hasRegistration = registration != null;
        boolean hasResult = result != null;

        // Never registered and no result -> never taken (Requirement 5)
        if (!hasRegistration && !hasResult) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }

        // Has registration or result (the test was registered for or has data)
        if (hasResult) {
            // Passed: attended and passing result recorded (Requirement 4)
            if (Boolean.TRUE.equals(result.getPassed())) {
                return TestStatus.PASSED;
            }
            // Failing result recorded but attendance determines treatment (Requirement 1 & 2)
            if (Boolean.FALSE.equals(result.getPassed())) {
                if (result.isAttended()) {
                    // Attended AND graded as fail -> Failed
                    return TestStatus.FAILED;
                }
                // Absent: treated as "not taken", check due date (Requirement 2)
                boolean overdue = dueDate != null && now.isAfter(dueDate);
                return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
            }
        }

        // Registered or attended, but no pass/fail decision recorded -> awaiting grade
        // Never shown as failed or overdue (Requirement 3)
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
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int goalsAchieved,
            int totalGoals,
            int testsRegistered,
            int testsPassed,
            int testsFailed,
            String nextUnit,
            String nextTest,
            ParticipantStatus status,
            int courseRunsCount,
            int totalTestFailures,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean registeredAhead
    ) {}

    /** Summary row for the next-test distribution across a run's participants. */
    public record NextTestSummaryRow(
            Test test,
            int upNext,
            int secondOrLaterTry
    ) {}

    /**
     * Returns overview rows for participants, excluding staff users and those with
     * only demo-run enrollments. Test progress is aggregated across all non-demo
     * runs the participant is enrolled in.
     */
    public List<ParticipantOverviewRow> getInstructorOverview(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();
        LocalDate today = LocalDate.now(ZoneId.of("Europe/Berlin"));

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

            // Exclude staff users (Requirement 6)
            if (userRepository.findById(user.getId())
                    .map(User::isStaff).orElse(false)) {
                continue;
            }

            String pace = cu.getPace();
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

            // Cross-run progress: aggregate test results by test ID across all non-demo runs (Requirements 2 and 6)
            Set<Long> testIdsWithData = new HashSet<>();
            Map<Long, Boolean> testPassedMap = new HashMap<>(); // testId -> has passed
            
            // Count total failed sittings: each attended+failed result counts as one failure
            int totalTestFailures = 0;
            // Per-test failed sitting count for open failures computation
            Map<Long, Integer> testFailureCountMap = new HashMap<>();
            // Track last attended test date for days-since-last-attended
            LocalDateTime lastAttendedDateTime = null;
            // Check if any registration is in the future
            boolean registeredAhead = false;

            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            for (TestRegistration tr : registrations) {
                testIdsWithData.add(tr.getTest().getId());
                
                // Check if registered ahead (future scheduled date)
                if (tr.getTestDate().getScheduledAt().toLocalDate().isAfter(today)) {
                    registeredAhead = true;
                }
                
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent()) {
                    TestResult r = result.get();
                    if (Boolean.TRUE.equals(r.getPassed())) {
                        testPassedMap.put(tr.getTest().getId(), true);
                    }
                    // Attended at all (for days since last attended)
                    if (r.isAttended()) {
                        LocalDateTime scheduled = tr.getTestDate().getScheduledAt();
                        if (lastAttendedDateTime == null || scheduled.isAfter(lastAttendedDateTime)) {
                            lastAttendedDateTime = scheduled;
                        }
                    }
                    // Count each failed sitting (attended + fail)
                    if (Boolean.FALSE.equals(r.getPassed()) && r.isAttended()) {
                        totalTestFailures++;
                        Long testId = tr.getTest().getId();
                        testFailureCountMap.merge(testId, 1, Integer::sum);
                    }
                }
            }

            int registered = testIdsWithData.size();
            // Count completed tests: those that have been passed at least once
            int passedCount = 0;
            // Count failed tests: those that were recorded as failed but never passed (across any run)
            int failedCount = 0;
            for (Long testId : testIdsWithData) {
                boolean everPassed = Boolean.TRUE.equals(testPassedMap.get(testId));
                if (everPassed) {
                    passedCount++;
                } else {
                    // Only count as failed if there is a failed result and no passing result
                    if (testFailureCountMap.getOrDefault(testId, 0) > 0) {
                        failedCount++;
                    }
                }
            }

            // Next unit: the first (by running number) not yet completed; "—" if all done.
            String nextUnit = "—";
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (up == null || up.getFinishedAt() == null) {
                    nextUnit = unit.getTitle();
                    break;
                }
            }

            // Next test: the first (by running number) not yet passed; "—" if all passed.
            String nextTest = "—";
            Test nextTestObj = null;
            for (Test test : tests) {
                boolean everPassed = Boolean.TRUE.equals(testPassedMap.get(test.getId()));
                if (!everPassed) {
                    nextTest = test.getTitle();
                    nextTestObj = test;
                    break;
                }
            }

            // Open failures: failed sittings of the next test only
            Integer openFailures = null;
            if (nextTestObj != null) {
                openFailures = testFailureCountMap.getOrDefault(nextTestObj.getId(), 0);
            }

            // Days since last attended test
            Integer daysSinceLastAttended = null;
            if (lastAttendedDateTime != null) {
                LocalDate lastAttendedDate = lastAttendedDateTime.toLocalDate();
                daysSinceLastAttended = (int) java.time.temporal.ChronoUnit.DAYS.between(lastAttendedDate, today);
            }

            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                boolean everPassed = Boolean.TRUE.equals(testPassedMap.get(test.getId()));

                if (everPassed) {
                    continue; // passed is not overdue
                }

                TestRegistration firstReg = registrations.stream()
                        .filter(tr -> tr.getTest().getId().equals(test.getId()))
                        .findFirst().orElse(null);

                // For overdue calculation: use the actual registration status
                boolean isFailed = testFailureCountMap.getOrDefault(test.getId(), 0) > 0;

                final TestResult[] resultHolder = new TestResult[1];
                if (firstReg != null) {
                    testResultRepository.findByTestRegistration(firstReg).ifPresent(r -> resultHolder[0] = r);
                }

                TestStatus localStatus = calculateTestStatus(firstReg, resultHolder[0], testSchedule.get(test.getId()), now);
                if (localStatus == TestStatus.OVERDUE || (isFailed && !everPassed)) {
                    testsOverdue++;
                }
            }

            ParticipantStatus overall;
            if (unitsOverdue >= 4 || testsOverdue >= 2) {
                overall = ParticipantStatus.RED;
            } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
                overall = ParticipantStatus.YELLOW;
            } else {
                overall = ParticipantStatus.GREEN;
            }

            // Course runs count: number of non-demo runs this user is enrolled in (Requirement 5)
            long courseRunsCount = courseRunEnrollmentRepository.countNonDemoByUserAndCourseId(user, course.getId());

            rows.add(new ParticipantOverviewRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passedCount, failedCount, nextUnit, nextTest, overall,
                    (int) courseRunsCount, totalTestFailures, openFailures, daysSinceLastAttended, registeredAhead));
        }
        return rows;
    }

    /**
     * Build the next-test summary for a run's participants. For each course test,
     * counts how many have it as their next test and how many of those have
     * at least one failed sitting (i.e., this is a 2nd+ try).
     */
    public List<NextTestSummaryRow> getNextTestSummary(Course course, de.pacer.domain.CourseRun run,
                                                        List<de.pacer.domain.CourseUser> participants) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);

        // Build summary counts per test
        Map<Long, Integer> upNextCount = new HashMap<>();
        Map<Long, Integer> secondPlusTryCount = new HashMap<>();
        for (Test t : tests) {
            upNextCount.put(t.getId(), 0);
            secondPlusTryCount.put(t.getId(), 0);
        }

        // For each participant, find their next test and check if they have failures of it
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();

            // Exclude staff users
            if (userRepository.findById(user.getId())
                    .map(User::isStaff).orElse(false)) {
                continue;
            }

            // Find passed tests across all non-demo runs
            Set<Long> passedTestIds = new HashSet<>();
            Map<Long, Integer> failureCountMap = new HashMap<>();

            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            for (TestRegistration tr : registrations) {
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent()) {
                    TestResult r = result.get();
                    if (Boolean.TRUE.equals(r.getPassed())) {
                        passedTestIds.add(tr.getTest().getId());
                    }
                    if (Boolean.FALSE.equals(r.getPassed()) && r.isAttended()) {
                        failureCountMap.merge(tr.getTest().getId(), 1, Integer::sum);
                    }
                }
            }

            // Find next test (first not passed)
            for (Test t : tests) {
                if (!passedTestIds.contains(t.getId())) {
                    // This participant has this test up next
                    upNextCount.merge(t.getId(), 1, Integer::sum);
                    // Check if they have any failures of this test (2nd+ try)
                    if (failureCountMap.getOrDefault(t.getId(), 0) > 0) {
                        secondPlusTryCount.merge(t.getId(), 1, Integer::sum);
                    }
                    break; // only counts toward ONE test's up-next
                }
            }
            // If all tests passed, contributes to no test's up-next count
        }

        List<NextTestSummaryRow> summaryRows = new ArrayList<>();
        for (Test t : tests) {
            summaryRows.add(new NextTestSummaryRow(
                    t,
                    upNextCount.getOrDefault(t.getId(), 0),
                    secondPlusTryCount.getOrDefault(t.getId(), 0)
            ));
        }
        return summaryRows;
    }

}
