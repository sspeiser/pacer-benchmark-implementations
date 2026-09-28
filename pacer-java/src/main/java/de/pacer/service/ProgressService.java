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
     * Extended row for the per-run overview with additional metrics.
     * totalTestFailures — total failed sittings across all tests and runs.
     * openFailures — failed sittings of the next test only (null if no next test).
     * daysSinceLastAttended — whole days since last attended test (null if never attended).
     * registeredAhead — whether any registration is for a future date.
     */
    public record CourseRunParticipantRow(
            User user,
            String pace,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int goalsAchieved,
            int totalGoals,
            int testsRegistered,
            int testsPassed,
            int totalTestFailures,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean registeredAhead,
            ParticipantStatus status,
            int courseRuns,
            Test nextTest
    ) {}

    /**
     * Summary row for the next-test distribution below the participant table.
     */
    public record NextTestSummaryRow(
            Test test,
            int upNext,
            int secondOrLaterTry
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

    /**
     * Count the total number of failed sittings (attended + graded as fail) for a user
     * across all tests and all runs. Each individual failure counts separately.
     */
    private int countTotalTestFailures(User user, Long courseId) {
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, courseId);
        int failures = 0;
        for (TestRegistration tr : registrations) {
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
            if (resultOpt.isPresent()) {
                TestResult r = resultOpt.get();
                // Only attended-and-fail counts as a failure sitting
                if (r.isAttended() && Boolean.FALSE.equals(r.getPassed())) {
                    failures++;
                }
            }
        }
        return failures;
    }

    /**
     * Count the number of failed sittings specifically for a given test.
     * Only attended results with passed=false count.
     */
    private int countFailedSittingsOfTest(User user, Test test) {
        List<TestRegistration> regs = testRegistrationRepository.findByUserAndTestId(user, test.getId());
        int failures = 0;
        for (TestRegistration reg : regs) {
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(reg);
            if (resultOpt.isPresent()) {
                TestResult r = resultOpt.get();
                if (r.isAttended() && Boolean.FALSE.equals(r.getPassed())) {
                    failures++;
                }
            }
        }
        return failures;
    }

    /**
     * Find the user's next test — the lowest-numbered test they haven't passed.
     * Returns null if they've passed all tests.
     */
    private Test getNextTest(User user, List<Test> tests) {
        for (Test test : tests) {
            if (!hasTestPassResult(user, test)) {
                return test;
            }
        }
        return null;
    }

    /**
     * Find the most recent date a user attended any test, across all courses.
     * Returns null if they've never attended a test.
     */
    private LocalDate getLastAttendedDate(User user, Long courseId) {
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, courseId);
        LocalDate lastDate = null;
        for (TestRegistration tr : registrations) {
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
            if (resultOpt.isPresent()) {
                TestResult r = resultOpt.get();
                if (r.isAttended()) {
                    // Use the scheduledAt date from the test date, not recordedAt
                    LocalDate testDate = tr.getTestDate().getScheduledAt().toLocalDate();
                    if (lastDate == null || testDate.isAfter(lastDate)) {
                        lastDate = testDate;
                    }
                }
            }
        }
        return lastDate;
    }

    /**
     * Check whether a user has any test registration for a date still in the future.
     */
    private boolean hasFutureRegistration(User user, Long courseId) {
        LocalDateTime now = LocalDateTime.now();
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, courseId);
        for (TestRegistration tr : registrations) {
            // Compare the scheduledAt date of the test date to now
            if (tr.getTestDate().getScheduledAt().isAfter(now)) {
                return true;
            }
        }
        return false;
    }

    /**
     * Build enriched participant rows for the per-run overview page.
     */
    public List<CourseRunParticipantRow> getCourseRunOverview(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();

        // Precompute goal counts per unit
        int totalGoals = 0;
        for (Unit unit : units) {
            totalGoals += learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
        }

        LocalDate today = LocalDate.now();
        List<CourseRunParticipantRow> rows = new ArrayList<>();

        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            String pace = cu.getPace();

            // Unit progress
            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            int started = 0, completed = 0;
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getStartedAt() != null) started++;
                if (up.getFinishedAt() != null) completed++;
            }

            // Goals achieved
            int goalsAchieved = learningGoalProgressRepository.findByUserAndCourseId(user, course.getId()).size();

            // Test registration and pass counts (unique tests registered, unique tests passed)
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

            // Total test failures: count each individual failed sitting
            int totalFailures = countTotalTestFailures(user, course.getId());

            // Next test
            Test nextTestObj = getNextTest(user, tests);

            // Open failures: failed sittings of the next test (null if no next test)
            Integer openFailures;
            if (nextTestObj != null) {
                openFailures = countFailedSittingsOfTest(user, nextTestObj);
            } else {
                openFailures = null;
            }

            // Days since last attended
            Integer daysSinceLastAttended;
            LocalDate lastAttended = getLastAttendedDate(user, course.getId());
            if (lastAttended != null) {
                daysSinceLastAttended = (int) java.time.temporal.ChronoUnit.DAYS.between(lastAttended, today);
            } else {
                daysSinceLastAttended = null;
            }

            // Registered ahead: any registration for a future date
            boolean registeredAhead = hasFutureRegistration(user, course.getId());

            // Course runs count
            int courseRuns = (int) courseRunEnrollmentRepository.countDistinctNonDemoRunsForUserAndCourse(user, course.getId());

            // Status calculation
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

            rows.add(new CourseRunParticipantRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, totalFailures, openFailures,
                    daysSinceLastAttended, registeredAhead, overall, courseRuns, nextTestObj));
        }
        return rows;
    }

    /**
     * Build the next-test summary for a run's participants.
     * For each test in the course, count how many have it as their next test,
     * and how many of those are on a second-or-later try (have at least one failure).
     */
    public List<NextTestSummaryRow> getNextTestSummary(Course course, List<CourseRunParticipantRow> participantRows) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<NextTestSummaryRow> summary = new ArrayList<>();

        for (Test test : tests) {
            int upNext = 0;
            int secondOrLater = 0;

            for (CourseRunParticipantRow row : participantRows) {
                if (row.nextTest != null && row.nextTest.getId().equals(test.getId())) {
                    upNext++;
                    // Check if they have any failed sitting of this test
                    if (row.openFailures != null && row.openFailures > 0) {
                        secondOrLater++;
                    }
                }
            }

            summary.add(new NextTestSummaryRow(test, upNext, secondOrLater));
        }
        return summary;
    }
}
