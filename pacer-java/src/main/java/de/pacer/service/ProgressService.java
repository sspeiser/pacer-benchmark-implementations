package de.pacer.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;

import java.time.*;
import java.time.temporal.ChronoUnit;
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
            int openFailures,
            Integer daysSinceLastAttended,
            boolean hasFutureRegistration,
            Long nextTestId
    ) {}

    /** Summary row for the next-test summary table shown below participant list. */
    public record NextTestSummaryRow(
            Test test,
            int upNext,
            int secondPlusTry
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
            Map<Long, Boolean> testFailedMap = new HashMap<>(); // testId -> is failed (attended + fail, never passed)

            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                testIdsWithData.add(testId);
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent()) {
                    TestResult r = result.get();
                    if (Boolean.TRUE.equals(r.getPassed())) {
                        testPassedMap.put(testId, true);
                    } else if (Boolean.FALSE.equals(r.getPassed()) && r.isAttended()) {
                        // Requirement 1: failed only if attended AND graded as fail
                        testFailedMap.merge(testId, true, Boolean::logicalOr);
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
                    if (Boolean.TRUE.equals(testFailedMap.get(testId))) {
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
            for (Test test : tests) {
                boolean everPassed = Boolean.TRUE.equals(testPassedMap.get(test.getId()));
                if (!everPassed) {
                    nextTest = test.getTitle();
                    break;
                }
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
                long countWithData = registrations.stream()
                        .filter(tr -> tr.getTest().getId().equals(test.getId()))
                        .count();

                if (everPassed) {
                    continue; // passed is not overdue
                }

                TestRegistration firstReg = registrations.stream()
                        .filter(tr -> tr.getTest().getId().equals(test.getId()))
                        .findFirst().orElse(null);

                // For overdue calculation: use the actual registration status
                boolean isFailed = Boolean.TRUE.equals(testFailedMap.get(test.getId()));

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
                    (int) courseRunsCount,
                    // New fields for run overview - not used in course-wide view
                    0, 0, null, false, null));
        }
        return rows;
    }

    /**
     * Returns overview rows for participants scoped to a single run, computed over
     * the participant's whole history in the course. Also returns a summary of how
     * this run's participants are distributed across tests.
     */
    public record CourseRunOverviewData(
            List<ParticipantOverviewRow> rows,
            List<NextTestSummaryRow> summary
    ) {}

    /**
     * Computes overview data for a course run, including per-participant metrics and
     * the next-test summary. Each figure is derived from registrations and results.
     */
    public CourseRunOverviewData getCourseRunOverview(Course course,
                                                      List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);

        // Precompute goal counts per unit
        int totalGoals = 0;
        for (Unit unit : units) {
            totalGoals += learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
        }

        List<ParticipantOverviewRow> rows = new ArrayList<>();
        // Map from test ID -> count of participants who have it as next test
        Map<Integer, Integer> nextTestCountByNumber = new HashMap<>();
        // Map from test ID -> count of those up-next participants who have at least one failed sitting
        Map<Integer, Integer> secondPlusTryByNumber = new HashMap<>();

        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();

            // Exclude staff users (Requirement 6)
            if (userRepository.findById(user.getId())
                    .map(User::isStaff).orElse(false)) {
                continue;
            }

            String pace = cu.getPace();
            LocalDateTime now = LocalDateTime.now(ProgressService.BERLIN);

            // ---- Units progress ----
            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            int started = 0, completed = 0;
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getStartedAt() != null) started++;
                if (up.getFinishedAt() != null) completed++;
            }

            // ---- Goals achieved ----
            List<LearningGoalProgress> goalProgresses = learningGoalProgressRepository.findByUserAndCourseId(user, course.getId());
            int goalsAchieved = goalProgresses.size();

            // ---- Test progress (aggregated across all non-demo runs) ----
            Set<Long> testIdsWithData = new HashSet<>();
            Map<Long, Boolean> testPassedMap = new HashMap<>();  // testId -> has passing result

            // Map from testId -> set of registration IDs that are failed sittings (attended + not passed)
            Map<Long, Set<Long>> testFailedSittingIds = new HashMap<>();

            LocalDateTime lastAttendedAt = null;  // most recent attended test date
            boolean hasFutureRegistration = false;

            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                testIdsWithData.add(testId);

                // Track future registrations: check if testDate scheduledAt is in the future
                if (tr.getTestDate().getScheduledAt() != null && tr.getTestDate().getScheduledAt().isAfter(now)) {
                    hasFutureRegistration = true;
                }

                Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
                if (resultOpt.isPresent()) {
                    TestResult r = resultOpt.get();
                    if (Boolean.TRUE.equals(r.getPassed())) {
                        testPassedMap.put(testId, true);
                    } else if (Boolean.FALSE.equals(r.getPassed()) && r.isAttended()) {
                        // Attended and graded as fail: count as a failed sitting
                        testFailedSittingIds.computeIfAbsent(testId, k -> new HashSet<>()).add(tr.getId());
                    }

                    // Track most recent attended test date (for days since last attended)
                    if (r.isAttended() && r.getTestRegistration().getTestDate().getScheduledAt() != null) {
                        LocalDateTime scheduled = r.getTestRegistration().getTestDate().getScheduledAt();
                        if (lastAttendedAt == null || scheduled.isAfter(lastAttendedAt)) {
                            lastAttendedAt = scheduled;
                        }
                    }
                }
            }

            int registered = testIdsWithData.size();

            // Count passed tests: those with at least one passing result
            int passedCount = 0;
            for (Long testId : testIdsWithData) {
                if (Boolean.TRUE.equals(testPassedMap.get(testId))) {
                    passedCount++;
                }
            }

            // Total test failures: sum of ALL failed sittings across all tests
            int totalTestFailures = 0;
            for (Set<Long> sittingIds : testFailedSittingIds.values()) {
                totalTestFailures += sittingIds.size();
            }

            // ---- Determine next test (lowest-numbered not yet passed) ----
            Test nextTest = null;
            String nextTestTitle = "\u2014";  // em dash
            for (Test test : tests) {
                boolean everPassed = Boolean.TRUE.equals(testPassedMap.get(test.getId()));
                if (!everPassed) {
                    nextTest = test;
                    nextTestTitle = test.getTitle();
                    break;
                }
            }

            // Open failures: failed sittings of the next test only
            int openFailures = 0;
            Long finalNextTestId = nextTest != null ? nextTest.getId() : null;
            if (finalNextTestId != null) {
                openFailures = testFailedSittingIds.getOrDefault(finalNextTestId, Set.of()).size();
            }

            // Days since last attended
            Integer daysSinceLastAttended = null;
            if (lastAttendedAt != null) {
                daysSinceLastAttended = (int) Math.abs(ChronoUnit.DAYS.between(lastAttendedAt.toLocalDate(), now.toLocalDate()));
            }

            // ---- Next unit (for existing backward compat columns, unused in run view after this) ----
            String nextUnitTitle = "\u2014";
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (up == null || up.getFinishedAt() == null) {
                    nextUnitTitle = unit.getTitle();
                    break;
                }
            }

            // ---- Status calculation ----
            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus uStatus = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (uStatus == UnitStatus.OVERDUE || uStatus == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                boolean everPassed = Boolean.TRUE.equals(testPassedMap.get(test.getId()));
                if (everPassed) continue;

                TestRegistration firstReg = registrations.stream()
                        .filter(tr -> tr.getTest().getId().equals(test.getId()))
                        .findFirst().orElse(null);

                final TestResult[] resultHolder = new TestResult[1];
                if (firstReg != null) {
                    testResultRepository.findByTestRegistration(firstReg).ifPresent(r -> resultHolder[0] = r);
                }

                boolean isFailed = testFailedSittingIds.containsKey(test.getId()) && !testFailedSittingIds.get(test.getId()).isEmpty();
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

            // Course runs count: number of non-demo runs this user is enrolled in
            long courseRunsCount = courseRunEnrollmentRepository.countNonDemoByUserAndCourseId(user, course.getId());

            rows.add(new ParticipantOverviewRow(
                    user, pace, started, completed, units.size(),
                    goalsAchieved, totalGoals, registered, passedCount, 0, // failedCount unused now
                    nextUnitTitle, null, // nextTest title not shown in run view
                    overall,
                    (int) courseRunsCount,
                    totalTestFailures, openFailures, daysSinceLastAttended, hasFutureRegistration,
                    finalNextTestId
            ));

            // Track for summary: if user has a next test, increment that test's count
            if (nextTest != null) {
                int runningNumber = nextTest.getRunningNumber();
                nextTestCountByNumber.merge(runningNumber, 1, Integer::sum);

                // Check if they have at least one failed sitting of this test
                boolean hasFailedSitting = !testFailedSittingIds.getOrDefault(nextTest.getId(), Set.of()).isEmpty();
                if (hasFailedSitting) {
                    secondPlusTryByNumber.merge(runningNumber, 1, Integer::sum);
                }
            }
        }

        // Build summary rows: one per course test in running number order
        List<NextTestSummaryRow> summary = new ArrayList<>();
        for (Test test : tests) {
            int upNext = nextTestCountByNumber.getOrDefault(test.getRunningNumber(), 0);
            int secondPlusTry = secondPlusTryByNumber.getOrDefault(test.getRunningNumber(), 0);
            summary.add(new NextTestSummaryRow(test, upNext, secondPlusTry));
        }

        return new CourseRunOverviewData(rows, summary);
    }
}
