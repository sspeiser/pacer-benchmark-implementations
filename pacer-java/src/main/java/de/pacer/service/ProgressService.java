package de.pacer.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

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
        NOT_REGISTERED, PENDING_GRADE, PASSED, FAILED, OVERDUE;

        public String cssClass() {
            return switch (this) {
                case NOT_REGISTERED -> "grey";
                case PENDING_GRADE -> "pending";
                case PASSED -> "passed";
                case FAILED, OVERDUE -> "red";
            };
        }

        public String label() {
            return switch (this) {
                case NOT_REGISTERED -> "Not yet due";
                case PENDING_GRADE -> "Registered";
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

    /**
     * Calculate test status based on attendance (authoritative) and grading state.
     *
     * Rules:
     * - No registration: NOT_REGISTERED (before due) or OVERDUE (after due)
     * - Registered/attended with result:
     *   - Attended + passed=true -> PASSED
     *   - Attended + passed=false -> FAILED
     *   - Attended + no pass/fail (even with score only) -> PENDING_GRADE
     *   - Not attended (absent) -> treated as not taken: NOT_REGISTERED or OVERDUE based on due date
     * - Registered but no result -> PENDING_GRADE
     */
    public TestStatus calculateTestStatus(TestRegistration registration, TestResult result, LocalDateTime dueDate, LocalDateTime now) {
        boolean overdue = dueDate != null && now.isAfter(dueDate);

        if (registration == null) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }

        // No result at all: the test hasn't been sat/graded yet
        if (result == null) {
            return TestStatus.PENDING_GRADE;
        }

        // ATTENDANCE IS AUTHORITATIVE
        // If not attended, treat as "not taken" — regardless of any stray pass/fail value
        if (!result.isAttended()) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }

        // Attended: check for recorded pass/fail
        Boolean passed = result.getPassed();
        if (Boolean.TRUE.equals(passed)) {
            return TestStatus.PASSED;
        }
        if (Boolean.FALSE.equals(passed)) {
            return TestStatus.FAILED;
        }

        // Attended but no pass/fail recorded (even if score exists) -> awaiting grade
        return TestStatus.PENDING_GRADE;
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
            int totalTestsFailed,
            Integer openFailures,
            Integer daysSinceLastAttended,
            Boolean registeredAhead
    ) {}

    @Transactional(readOnly = true)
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

        // Precompute non-demo enrollment counts per user
        Map<Long, Long> nonDemoEnrollmentCounts = new HashMap<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User u = cu.getUser();
            long cnt = courseRunEnrollmentRepository.countNonDemoByUserAndCourseId(u, course.getId());
            nonDemoEnrollmentCounts.put(u.getId(), cnt);
        }

        List<ParticipantOverviewRow> rows = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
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

            // Cross-run test aggregation: use non-demo registrations across all runs
            List<TestRegistration> registrations = testRegistrationRepository.findNonDemoByUserAndCourseId(user, course.getId());

            // Track per test: best pass status (true=passed, false=all attempts failed/absent), and whether attended at least once
            Map<Long, Boolean> passedPerTest = new HashMap<>(); // testId -> true if any run shows a passing result
            Map<Long, Boolean> attendedPerTest = new HashMap<>(); // testId -> true if ever attended a test date
            
            // Count total failed sittings (attended + graded as fail)
            int totalTestsFailed = 0;
            // Count failed sittings per test (for open failures on next test)
            Map<Long, Integer> failedSittingsPerTest = new HashMap<>();
            // Track most recent attended test date
            LocalDateTime lastAttendedAt = null;
            // Check for future registrations
            boolean registeredAhead = false;

            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent()) {
                    TestResult r = result.get();
                    // Track attendance: once attended in any run, always stay as attended
                    Boolean prevAttended = attendedPerTest.get(testId);
                    if (prevAttended == null) {
                        attendedPerTest.put(testId, r.isAttended());
                    } else if (!Boolean.TRUE.equals(prevAttended) && r.isAttended()) {
                        // Update from not-attended to attended if this result shows attendance
                        attendedPerTest.put(testId, true);
                    }

                    // Count failed sittings: attended AND graded as fail
                    if (r.isAttended() && Boolean.FALSE.equals(r.getPassed())) {
                        totalTestsFailed++;
                        failedSittingsPerTest.merge(testId, 1, Integer::sum);
                    }
                    
                    // Track most recent attended test date - use the scheduled date of the test
                    if (r.isAttended()) {
                        LocalDateTime testScheduledAt = tr.getTestDate().getScheduledAt();
                        if (testScheduledAt != null) {
                            if (lastAttendedAt == null || testScheduledAt.isAfter(lastAttendedAt)) {
                                lastAttendedAt = testScheduledAt;
                            }
                        }
                    }

                    // Track best pass/fail: only record if there's an actual pass/fail decision
                    // A result with score but no pass/fail means "pending grade", not failed
                    if (r.getPassed() != null) {
                        Boolean prevPassed = passedPerTest.get(testId);
                        boolean thisPassed = Boolean.TRUE.equals(r.getPassed());
                        if (prevPassed == null || thisPassed) {
                            passedPerTest.put(testId, thisPassed);
                        }
                    } else if (!passedPerTest.containsKey(testId)) {
                        // Has result but no pass/fail - mark as pending grade
                        passedPerTest.put(testId, null);
                    }
                } else {
                    // No result yet but registered
                    if (!passedPerTest.containsKey(testId)) {
                        passedPerTest.put(testId, null); // registered but no result yet
                    }
                }
                
                // Check if registration is for a future date
                TestDate td = tr.getTestDate();
                if (td != null && td.getScheduledAt().isAfter(now)) {
                    registeredAhead = true;
                }
            }

            int registered = 0, passed = 0, failed = 0;
            for (Long testId : passedPerTest.keySet()) {
                registered++;
                Boolean bestPassed = passedPerTest.get(testId);
                Boolean wasAttended = attendedPerTest.getOrDefault(testId, false);

                if (Boolean.TRUE.equals(bestPassed)) {
                    passed++;
                } else if (Boolean.FALSE.equals(bestPassed) && Boolean.TRUE.equals(wasAttended)) {
                    // Must have been attended AND graded as fail to count as failed
                    failed++;
                }
                // null means registered but no result; or absent with failing grade - neither counts as failed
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

            // Next test: the first (by running number) not yet passed; null if all passed.
            Long nextTestId = null;
            String nextTest = "—";
            for (Test test : tests) {
                boolean passedThis = Boolean.TRUE.equals(passedPerTest.get(test.getId()));
                if (!passedThis) {
                    nextTestId = test.getId();
                    nextTest = test.getTitle();
                    break;
                }
            }

            // Open failures: failed sittings of next test only; null if no next test
            Integer openFailures = (nextTestId != null) 
                    ? failedSittingsPerTest.getOrDefault(nextTestId, 0)
                    : null;

            // Days since last attended test
            Integer daysSinceLastAttended = null;
            if (lastAttendedAt != null) {
                ZoneId berlin = ZoneId.of("Europe/Berlin");
                LocalDate lastDate = lastAttendedAt.atZone(berlin).toLocalDate();
                LocalDate today = now.atZone(berlin).toLocalDate();
                daysSinceLastAttended = (int) java.time.temporal.ChronoUnit.DAYS.between(lastDate, today);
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
                Boolean passedResult = passedPerTest.get(test.getId());
                if (passedResult != null) {
                    TestStatus status = calculateAggregatedTestStatus(passedResult, attendedPerTest.getOrDefault(test.getId(), false), testSchedule.get(test.getId()), now);
                    if (status == TestStatus.FAILED || status == TestStatus.OVERDUE) testsOverdue++;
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

            long courseRunsCount = nonDemoEnrollmentCounts.getOrDefault(user.getId(), 0L);

            rows.add(new ParticipantOverviewRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, failed, nextUnit, nextTest, overall,
                    (int) courseRunsCount, totalTestsFailed, openFailures, daysSinceLastAttended, registeredAhead));
        }
        return rows;
    }

    /** 
     * Calculate test status for aggregated cross-run results.
     * Attendance is authoritative: if never attended, treat as "not taken".
     */
    private TestStatus calculateAggregatedTestStatus(Boolean passedResult, Boolean wasAttended, LocalDateTime dueDate, LocalDateTime now) {
        boolean overdue = dueDate != null && now.isAfter(dueDate);

        if (passedResult == null) {
            // No result recorded yet — registered but ungraded
            return TestStatus.PENDING_GRADE;
        }

        // If never attended, treat as "not taken" regardless of pass/fail value
        if (!Boolean.TRUE.equals(wasAttended)) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }

        // Attended and has result
        if (Boolean.TRUE.equals(passedResult)) return TestStatus.PASSED;
        if (Boolean.FALSE.equals(passedResult)) return TestStatus.FAILED;

        return TestStatus.PENDING_GRADE;
    }

    // =========================================================================
    // Next-test summary for a run's participants
    // =========================================================================

    /** Summary row for one test in the next-test distribution table. */
    public record NextTestSummaryRow(
            Test test,
            int upNext,
            int secondOrLaterTry
    ) {}

    /**
     * Computes, for each test of the course, how many of the run's participants
     * have that test as their next test, and how many of those are on a second-or-later try
     * (i.e., have at least one failed sitting of that test).
     */
    @Transactional(readOnly = true)
    public List<NextTestSummaryRow> computeNextTestSummary(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);

        // For each participant, find their next test and whether they have failed it before
        Map<Long, Integer> upNextByTestId = new HashMap<>();
        Map<Long, Integer> secondOrLaterByTestId = new HashMap<>();

        for (Test test : tests) {
            upNextByTestId.put(test.getId(), 0);
            secondOrLaterByTestId.put(test.getId(), 0);
        }

        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            
            // Find next test: first not yet passed
            Set<Long> passedTestIds = testRegistrationRepository.findPassedTestIdsByUser(user);
            Long nextTestId = null;
            for (Test t : tests) {
                if (!passedTestIds.contains(t.getId())) {
                    nextTestId = t.getId();
                    break;
                }
            }

            if (nextTestId == null) {
                // Passed all tests - contributes to nothing
                continue;
            }

            // Increment up-next for this test
            upNextByTestId.merge(nextTestId, 1, Integer::sum);

            // Check if they have at least one failed sitting of this next test
            List<TestRegistration> registrations = testRegistrationRepository.findNonDemoByUserAndCourseId(user, course.getId());
            boolean hasFailedThisTest = false;
            for (TestRegistration tr : registrations) {
                if (tr.getTest().getId().equals(nextTestId)) {
                    Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
                    if (resultOpt.isPresent()) {
                        TestResult r = resultOpt.get();
                        if (r.isAttended() && Boolean.FALSE.equals(r.getPassed())) {
                            hasFailedThisTest = true;
                            break;
                        }
                    }
                }
            }

            if (hasFailedThisTest) {
                secondOrLaterByTestId.merge(nextTestId, 1, Integer::sum);
            }
        }

        // Build result rows
        List<NextTestSummaryRow> summary = new ArrayList<>();
        for (Test test : tests) {
            int upNext = upNextByTestId.getOrDefault(test.getId(), 0);
            int secondOrLater = secondOrLaterByTestId.getOrDefault(test.getId(), 0);
            summary.add(new NextTestSummaryRow(test, upNext, Math.min(secondOrLater, upNext)));
        }
        return summary;
    }
}
