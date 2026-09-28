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

    /**
     * Calculate the displayed status for a test from the participant's perspective.
     *
     * Rules (authority order):
     * 1. Never registered → NOT_REGISTERED before due, OVERDUE after.
     * 2. Absent (attended=false) → treated as not-taken: NOT_REGISTERED before due, OVERDUE after.
     *    Any pass/fail value on an absent record is ignored per requirement 2.
     * 3. Attended with pass recorded → PASSED.
     * 4. Attended with fail recorded → FAILED.
     * 5. Registered or attended but no pass/fail decided → REGISTERED (never overdue).
     *    A score alone does not count as a decision.
     */
    public TestStatus calculateTestStatus(TestRegistration registration, TestResult result,
                                          LocalDateTime dueDate, LocalDateTime now) {
        boolean overdue = dueDate != null && now.isAfter(dueDate);

        // Never registered: unchanged behaviour
        if (registration == null) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }

        if (result != null) {
            // Attended is authoritative. Absent = never taken.
            if (!result.isAttended()) {
                return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
            }

            // Student attended — inspect the grading decision.
            if (Boolean.TRUE.equals(result.getPassed())) {
                return TestStatus.PASSED;
            }
            if (Boolean.FALSE.equals(result.getPassed())) {
                return TestStatus.FAILED;
            }
            // Attended but no pass/fail decided → awaiting a grade
            return TestStatus.REGISTERED;
        }

        // Registered, no result recorded yet → awaiting a grade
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
            int courseRuns
    ) {}

    /**
     * Row for the run-specific participant table with enriched metrics.
     */
    public record RunParticipantRow(
            User user,
            String pace,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int goalsAchieved,
            int totalGoals,
            int testsRegistered,
            int testsPassed,
            // Total failed sittings across all tests (each fail counts separately)
            int testFailures,
            // Failed sittings of the next test only; -1 if no next test (passed everything)
            int openFailures,
            // Days since last attended test; -1 if never attended any test
            long daysSinceLastAttended,
            // Whether user has any registration for a future date
            boolean registeredAhead,
            ParticipantStatus status,
            int courseRuns
    ) {}

    /**
     * Summary row: per-test distribution of next-up across this run's participants.
     */
    public record NextTestSummaryRow(
            int testNumber,
            String testTitle,
            // How many of this run's participants have this test as their "next test"
            int upNext,
            // Of those, how many already have at least one failed sitting of this test
            int secondPlusTry
    ) {}

    /**
     * Check if a user has passed a specific test in any of their enrolled runs.
     * Only attended results count as a pass.
     */
    private boolean hasTestPassResult(User user, Test test) {
        List<TestRegistration> regs = testRegistrationRepository.findByUserAndTestId(user, test.getId());
        for (TestRegistration reg : regs) {
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(reg);
            if (resultOpt.map(r -> r.isAttended() && Boolean.TRUE.equals(r.getPassed())).orElse(false)) {
                return true;
            }
        }
        return false;
    }

    /**
     * Check if a user has failed a specific test without any pass result across all runs.
     * Per requirement 1, a test is only failed when the student attended AND
     * a failing result was recorded. Absence does not count as a failure.
     */
    private boolean hasTestFailWithoutPass(User user, Test test) {
        List<TestRegistration> regs = testRegistrationRepository.findByUserAndTestId(user, test.getId());
        boolean hasPassed = false;
        boolean hasFailed = false;
        for (TestRegistration reg : regs) {
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(reg);
            if (resultOpt.isPresent()) {
                TestResult r = resultOpt.get();
                // Only attended results count toward pass/fail
                if (r.isAttended() && Boolean.TRUE.equals(r.getPassed())) hasPassed = true;
                else if (r.isAttended() && Boolean.FALSE.equals(r.getPassed())) hasFailed = true;
            }
        }
        // A test is failed only if there's an attended-and-failed result and no attended-and-passed result
        return hasFailed && !hasPassed;
    }

    /**
     * Get best registration/result for status calculation. Prefer passed, then any with result.
     */
    private TestStatusResult getBestTestStatus(User user, Long testId) {
        List<TestRegistration> regs = testRegistrationRepository.findByUserAndTestId(user, testId);
        
        TestRegistration bestReg = null;
        TestResult bestResult = null;
        
        // First pass: look for passed result
        for (TestRegistration reg : regs) {
            Optional<TestResult> resOpt = testResultRepository.findByTestRegistration(reg);
            if (resOpt.map(r -> Boolean.TRUE.equals(r.getPassed())).orElse(false)) {
                bestReg = reg;
                bestResult = resOpt.orElse(null);
                return new TestStatusResult(bestReg, bestResult);
            }
        }
        
        // Second pass: use first result found (passed or failed)
        for (TestRegistration reg : regs) {
            Optional<TestResult> resOpt = testResultRepository.findByTestRegistration(reg);
            if (resOpt.isPresent()) {
                if (bestReg == null || bestResult == null) {
                    bestReg = reg;
                    bestResult = resOpt.orElse(null);
                }
                // Continue looking for a pass result (shouldn't happen, but be thorough)
                if (Boolean.TRUE.equals(resOpt.get().getPassed())) {
                    return new TestStatusResult(bestReg, bestResult);
                }
            }
        }
        
        // Fallback to first registration without result
        if (bestReg == null && !regs.isEmpty()) {
            bestReg = regs.get(0);
        }
        
        return new TestStatusResult(bestReg, bestResult);
    }
    
    private record TestStatusResult(TestRegistration reg, TestResult result) {}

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

            // Aggregate test results by test number across ALL runs.
            // Per requirement 1, only attended-and-graded-as-fail tests count as failed.
            // Per requirement 2, absent tests never contribute to a failed count.
            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
            Set<Long> distinctTestIdsRegistered = new HashSet<>();
            Set<Long> testIdsPassed = new HashSet<>();
            Set<Long> testIdsFailed = new HashSet<>();
            
            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId(); // Tr is already loaded with test
                distinctTestIdsRegistered.add(testId);
                
                Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
                if (resultOpt.isPresent()) {
                    TestResult r = resultOpt.get();
                    // Only attended results count toward pass/fail
                    if (r.isAttended() && Boolean.TRUE.equals(r.getPassed())) {
                        testIdsPassed.add(testId);
                    } else if (r.isAttended() && Boolean.FALSE.equals(r.getPassed())) {
                        testIdsFailed.add(testId);
                    }
                }
            }

            // Deduplicate: registered = distinct tests, passed overrides failed for same test
            int registered = distinctTestIdsRegistered.size();
            // Passed count = tests with at least one attended-and-passed result
            int passed = testIdsPassed.size();
            // Only count as failed if there's an attended fail and no attended pass for that test
            testIdsFailed.removeAll(testIdsPassed);
            int failed = testIdsFailed.size();

            // Course runs count: distinct non-demo runs user is enrolled in
            int courseRuns = (int) courseRunEnrollmentRepository.countDistinctNonDemoRunsForUserAndCourse(user, course.getId());

            // Next unit: the first (by running number) not yet completed; "—" if all done.
            String nextUnit = "—";
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (up == null || up.getFinishedAt() == null) {
                    nextUnit = unit.getTitle();
                    break;
                }
            }

            // Next test: the first (by running number) not yet passed in ANY run; "—" if all passed.
            String nextTest = "—";
            for (Test test : tests) {
                boolean anyPassed = hasTestPassResult(user, test);
                if (!anyPassed) {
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
                TestStatusResult best = getBestTestStatus(user, test.getId());
                TestStatus status = calculateTestStatus(best.reg(), best.result(), testSchedule.get(test.getId()), now);
                if (status == TestStatus.OVERDUE || status == TestStatus.FAILED) testsOverdue++;
            }

            ParticipantStatus overall;
            if (unitsOverdue >= 4 || testsOverdue >= 2) {
                overall = ParticipantStatus.RED;
            } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
                overall = ParticipantStatus.YELLOW;
            } else {
                overall = ParticipantStatus.GREEN;
            }

            rows.add(new ParticipantOverviewRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, failed, nextUnit, nextTest, overall, courseRuns));
        }
        return rows;
    }

    // =========================================================================
    // Course run overview (enriched per-run metrics)
    // =========================================================================

    /**
     * Build the run-specific participant overview with enriched per-student metrics.
     * Returns both participant rows and a summary table of next-test distribution.
     */
    public record RunOverviewResult(
            List<RunParticipantRow> participantRows,
            List<NextTestSummaryRow> summaryRows
    ) {}

    /**
     * Determine the "next test" for a user: the lowest-numbered test they have not passed.
     * Returns null if they've passed every test.
     */
    private Test findNextTest(User user, List<Test> tests) {
        for (Test test : tests) {
            if (!hasTestPassResult(user, test)) {
                return test;
            }
        }
        return null; // passed everything
    }

    /**
     * Compute the enriched overview for a course run's participants.
     * All per-student figures are computed over their entire history in the course (all runs).
     * The summary table is scoped to this run's participants only.
     */
    public RunOverviewResult getCourseRunOverview(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now(BERLIN);

        // Precompute goal counts per unit
        int totalGoals = 0;
        for (Unit unit : units) {
            totalGoals += learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
        }

        List<RunParticipantRow> rows = new ArrayList<>();
        // Map from user -> their next test, to build summary later
        Map<Long, Test> userToNextTest = new LinkedHashMap<>();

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

            // Aggregate test registrations and results across ALL runs
            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
            Set<Long> distinctTestIdsRegistered = new HashSet<>();
            Set<Long> testIdsPassed = new HashSet<>();
            
            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                distinctTestIdsRegistered.add(testId);
                
                Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
                if (resultOpt.isPresent()) {
                    TestResult r = resultOpt.get();
                    if (r.isAttended() && Boolean.TRUE.equals(r.getPassed())) {
                        testIdsPassed.add(testId);
                    }
                }
            }

            int registered = distinctTestIdsRegistered.size();
            int passed = testIdsPassed.size();

            // Course runs count: distinct non-demo runs user is enrolled in
            int courseRuns = (int) courseRunEnrollmentRepository.countDistinctNonDemoRunsForUserAndCourse(user, course.getId());

            // --- New run-specific metrics ---

            // Requirement 1: Total test failures = count of all failed sittings (each attempt counts)
            int testFailures = (int) testResultRepository.countTotalFailedSittings(user, course.getId());

            // Find the next test for this participant
            Test nextTest = findNextTest(user, tests);

            // Requirement 2: Open failures = failed sittings of the next test
            int openFailures;
            if (nextTest != null) {
                openFailures = (int) testResultRepository.countFailedSittingsForTest(user, nextTest.getId());
            } else {
                // Passed everything - use -1 as placeholder
                openFailures = -1;
            }

            // Requirement 3: Days since last attended test
            long daysSinceLastAttended;
            LocalDateTime lastAttendedTime = testResultRepository.findLastAttendedTestDateTime(user, course.getId());
            if (lastAttendedTime != null) {
                java.time.Duration dur = java.time.Duration.between(lastAttendedTime, now);
                daysSinceLastAttended = dur.toDays();
            } else {
                // Never attended any test - use -1 as placeholder
                daysSinceLastAttended = -1;
            }

            // Requirement 4: Registered ahead - check if user has any future registration
            boolean registeredAhead = testRegistrationRepository.hasFutureRegistration(user, now);

            // Compute status (same logic as course-wide overview)
            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                TestStatusResult best = getBestTestStatus(user, test.getId());
                TestStatus status = calculateTestStatus(best.reg(), best.result(), testSchedule.get(test.getId()), now);
                if (status == TestStatus.OVERDUE || status == TestStatus.FAILED) testsOverdue++;
            }

            ParticipantStatus overall;
            if (unitsOverdue >= 4 || testsOverdue >= 2) {
                overall = ParticipantStatus.RED;
            } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
                overall = ParticipantStatus.YELLOW;
            } else {
                overall = ParticipantStatus.GREEN;
            }

            // Track next test for summary table
            if (nextTest != null) {
                userToNextTest.put(user.getId(), nextTest);
            }

            rows.add(new RunParticipantRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, testFailures, openFailures,
                    daysSinceLastAttended, registeredAhead, overall, courseRuns));
        }

        // Build summary table: for each test in the course, how many have it up next
        // and how many of those are on a 2nd+ try (have already failed this test)
        List<NextTestSummaryRow> summaryRows = new ArrayList<>();
        Map<Long, Integer> nextTestCounts = new HashMap<>(); // testId -> count
        Map<Long, Set<Long>> nextTestUserIds = new HashMap<>(); // testId -> set of user ids

        for (Map.Entry<Long, Test> entry : userToNextTest.entrySet()) {
            Long userId = entry.getKey();
            Test test = entry.getValue();
            Long testId = test.getId();
            nextTestCounts.merge(testId, 1, Integer::sum);
            nextTestUserIds.computeIfAbsent(testId, k -> new HashSet<>()).add(userId);
        }

        for (Test test : tests) {
            int upNext = nextTestCounts.getOrDefault(test.getId(), 0);
            int secondPlusTry = 0;
            if (upNext > 0 && nextTestUserIds.containsKey(test.getId())) {
                // Count how many of those users have at least one failed sitting of this test
                for (Long userId : nextTestUserIds.get(test.getId())) {
                    User u = userRepository.findById(userId).orElse(null);
                    if (u != null) {
                        long failures = testResultRepository.countFailuresForTest(u, test.getId());
                        if (failures > 0) secondPlusTry++;
                    }
                }
            }
            summaryRows.add(new NextTestSummaryRow(test.getRunningNumber(), test.getTitle(), upNext, secondPlusTry));
        }

        return new RunOverviewResult(rows, summaryRows);
    }
}
