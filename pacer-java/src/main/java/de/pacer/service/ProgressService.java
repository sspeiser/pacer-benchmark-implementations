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
                case PENDING_GRADE -> "registered";
                case PASSED -> "passed";
                case FAILED, OVERDUE -> "red";
            };
        }

        public String label() {
            return switch (this) {
                case NOT_REGISTERED -> "Not yet due";
                case PENDING_GRADE -> "Pending grade";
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

    // A test is FAILED only when the student attended and a failing result was
    // recorded (see AGENTS.md "Domain: Test States"). A recorded absence is
    // treated as a test not taken, regardless of any pass/fail value stored
    // against it; an attended-but-ungraded test is PENDING_GRADE, never OVERDUE.
    public TestStatus calculateTestStatus(TestRegistration registration, TestResult result, LocalDateTime dueDate, LocalDateTime now) {
        boolean overdue = dueDate != null && now.isAfter(dueDate);
        if (registration == null) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        if (result != null && !result.isAttended()) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        if (result != null) {
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;
        }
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
            String nextUnitTitle,
            String nextTestTitle,
            ParticipantStatus status
    ) {}

    private record OverviewContext(List<Unit> units, List<Test> tests, int totalGoals, LocalDateTime now) {}

    private OverviewContext buildOverviewContext(Course course) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalGoals = 0;
        for (Unit unit : units) {
            totalGoals += learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
        }
        return new OverviewContext(units, tests, totalGoals, LocalDateTime.now());
    }

    private ParticipantOverviewRow computeParticipantRow(Course course, OverviewContext ov, User user, String pace) {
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

        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
        Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
        int registered = registrations.size();
        int passed = 0;
        for (TestRegistration tr : registrations) {
            registrationByTestId.put(tr.getTest().getId(), tr);
            Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
            if (result.isPresent() && result.get().isAttended() && Boolean.TRUE.equals(result.get().getPassed())) passed++;
        }

        Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
        int unitsOverdue = 0;
        String nextUnitTitle = null;
        for (Unit unit : ov.units()) {
            UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), ov.now());
            if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            if (nextUnitTitle == null && status != UnitStatus.COMPLETED) nextUnitTitle = unit.getTitle();
        }

        Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
        int testsOverdue = 0;
        int testsFailed = 0;
        String nextTestTitle = null;
        for (Test test : ov.tests()) {
            TestRegistration reg = registrationByTestId.get(test.getId());
            TestResult result = reg == null ? null : testResultRepository.findByTestRegistration(reg).orElse(null);
            TestStatus status = calculateTestStatus(reg, result, testSchedule.get(test.getId()), ov.now());
            if (status == TestStatus.OVERDUE || status == TestStatus.FAILED) testsOverdue++;
            if (status == TestStatus.FAILED) testsFailed++;
            if (nextTestTitle == null && status != TestStatus.PASSED) nextTestTitle = test.getTitle();
        }

        ParticipantStatus overall;
        if (unitsOverdue >= 4 || testsOverdue >= 2) {
            overall = ParticipantStatus.RED;
        } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
            overall = ParticipantStatus.YELLOW;
        } else {
            overall = ParticipantStatus.GREEN;
        }

        return new ParticipantOverviewRow(user, pace, started, completed, ov.units().size(),
                goalsAchieved, ov.totalGoals(), registered, passed, testsFailed,
                nextUnitTitle, nextTestTitle, overall);
    }

    public List<ParticipantOverviewRow> getInstructorOverview(Course course, List<de.pacer.domain.CourseUser> participants) {
        OverviewContext ov = buildOverviewContext(course);
        List<ParticipantOverviewRow> rows = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            rows.add(computeParticipantRow(course, ov, cu.getUser(), cu.getPace()));
        }
        return rows;
    }

    // Richer per-student figures for a single run's overview page: total failed
    // sittings (not just "latest attempt is a fail"), open failures of the
    // participant's next test, days since their last attended test, and whether
    // they have any registration still ahead of them — all computed over the
    // participant's whole history in the course, matching the "number of course
    // runs" figure already on this page.
    public record RunParticipantRow(
            User user,
            String pace,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int testsRegistered,
            int testsPassed,
            int testFailuresTotal,
            Integer openFailures,
            Long daysSinceLastAttended,
            boolean registeredAhead,
            Test nextTest,
            ParticipantStatus status
    ) {}

    public record TestSummaryRow(Test test, int upNext, int secondPlusTry) {}

    public record RunOverviewResult(List<RunParticipantRow> rows, List<TestSummaryRow> testSummary) {}

    private RunParticipantRow computeRunParticipantRow(Course course, OverviewContext ov, User user, String pace) {
        List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        int started = 0, completed = 0;
        for (UnitProgress up : unitProgresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
            if (up.getStartedAt() != null) started++;
            if (up.getFinishedAt() != null) completed++;
        }

        Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
        int unitsOverdue = 0;
        for (Unit unit : ov.units()) {
            UnitStatus unitStatus = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), ov.now());
            if (unitStatus == UnitStatus.OVERDUE || unitStatus == UnitStatus.BEHIND) unitsOverdue++;
        }

        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
        Map<Long, TestRegistration> latestRegistrationByTestId = new HashMap<>();
        Map<Long, List<TestRegistration>> registrationsByTestId = new HashMap<>();
        Set<Long> passedTestIds = new HashSet<>();
        int registered = registrations.size();
        int passed = 0;
        int totalFailures = 0;
        LocalDateTime lastAttended = null;
        boolean registeredAhead = false;

        for (TestRegistration tr : registrations) {
            Long testId = tr.getTest().getId();
            latestRegistrationByTestId.put(testId, tr);
            registrationsByTestId.computeIfAbsent(testId, k -> new ArrayList<>()).add(tr);

            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            LocalDateTime scheduledAt = tr.getTestDate() != null ? tr.getTestDate().getScheduledAt() : null;
            if (result != null && result.isAttended()) {
                if (Boolean.TRUE.equals(result.getPassed())) {
                    passed++;
                    passedTestIds.add(testId);
                }
                if (Boolean.FALSE.equals(result.getPassed())) {
                    totalFailures++;
                }
                if (scheduledAt != null && (lastAttended == null || scheduledAt.isAfter(lastAttended))) {
                    lastAttended = scheduledAt;
                }
            }
            if (scheduledAt != null && scheduledAt.isAfter(ov.now())) {
                registeredAhead = true;
            }
        }

        Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
        int testsOverdue = 0;
        Test nextTest = null;
        for (Test test : ov.tests()) {
            TestRegistration reg = latestRegistrationByTestId.get(test.getId());
            TestResult result = reg == null ? null : testResultRepository.findByTestRegistration(reg).orElse(null);
            TestStatus status = calculateTestStatus(reg, result, testSchedule.get(test.getId()), ov.now());
            if (status == TestStatus.OVERDUE || status == TestStatus.FAILED) testsOverdue++;
            if (nextTest == null && !passedTestIds.contains(test.getId())) nextTest = test;
        }

        ParticipantStatus overall;
        if (unitsOverdue >= 4 || testsOverdue >= 2) {
            overall = ParticipantStatus.RED;
        } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
            overall = ParticipantStatus.YELLOW;
        } else {
            overall = ParticipantStatus.GREEN;
        }

        Integer openFailures = null;
        if (nextTest != null) {
            int failuresOfNextTest = 0;
            for (TestRegistration tr : registrationsByTestId.getOrDefault(nextTest.getId(), List.of())) {
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                    failuresOfNextTest++;
                }
            }
            openFailures = failuresOfNextTest;
        }

        Long daysSinceLastAttended = lastAttended == null ? null : ChronoUnit.DAYS.between(lastAttended, ov.now());

        return new RunParticipantRow(user, pace, started, completed, ov.units().size(),
                registered, passed, totalFailures, openFailures, daysSinceLastAttended,
                registeredAhead, nextTest, overall);
    }

    // Same roster/pace scoping as getInstructorOverview, but for a single run's
    // overview page: richer per-student figures (see RunParticipantRow) plus a
    // run-wide summary of which test each participant is heading into next.
    public RunOverviewResult getRunOverview(Course course, List<User> users, Map<Long, String> paceByUserId) {
        OverviewContext ov = buildOverviewContext(course);
        List<RunParticipantRow> rows = new ArrayList<>();
        for (User user : users) {
            String pace = paceByUserId.getOrDefault(user.getId(), "normal");
            rows.add(computeRunParticipantRow(course, ov, user, pace));
        }

        List<TestSummaryRow> summary = new ArrayList<>();
        for (Test test : ov.tests()) {
            int upNext = 0, secondPlus = 0;
            for (RunParticipantRow row : rows) {
                if (row.nextTest() != null && row.nextTest().getId().equals(test.getId())) {
                    upNext++;
                    if (row.openFailures() != null && row.openFailures() >= 1) secondPlus++;
                }
            }
            summary.add(new TestSummaryRow(test, upNext, secondPlus));
        }

        return new RunOverviewResult(rows, summary);
    }

    // =========================================================================
    // Student detail (read-only, whole-history view for an instructor)
    // =========================================================================

    public record StudentCourseRun(CourseRun courseRun, int sequence) {}

    public record StudentUnitProgress(Unit unit, LocalDateTime startedAt, LocalDateTime finishedAt) {}

    public record StudentTestSitting(Test test, TestDate testDate, TestResult result) {}

    public record StudentDetail(
            RunParticipantRow stats,
            long courseRunCount,
            List<StudentCourseRun> courseRuns,
            List<StudentUnitProgress> finishedUnits,
            List<StudentUnitProgress> inProgressUnits,
            List<StudentTestSitting> testHistory
    ) {}

    // Everything a student detail page needs, aggregated over the student's whole
    // history in the course - same figures as the run overview (RunParticipantRow),
    // plus the runs they've been enrolled in, their unit progress split into
    // finished/in-progress, and their full test-sitting history.
    public StudentDetail getStudentDetail(Course course, User student, String pace) {
        OverviewContext ov = buildOverviewContext(course);
        RunParticipantRow stats = computeRunParticipantRow(course, ov, student, pace);
        long courseRunCount = courseRunEnrollmentRepository.countByUserAndCourseIdExcludingDemo(student, course.getId());

        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByUserAndCourseId(student, course.getId());
        List<StudentCourseRun> courseRuns = enrollments.stream()
                .map(e -> new StudentCourseRun(e.getCourseRun(), e.getSequence()))
                .toList();

        List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(student, course.getId());
        List<StudentUnitProgress> finishedUnits = new ArrayList<>();
        List<StudentUnitProgress> inProgressUnits = new ArrayList<>();
        for (UnitProgress up : unitProgresses) {
            if (up.getFinishedAt() != null) {
                finishedUnits.add(new StudentUnitProgress(up.getUnit(), up.getStartedAt(), up.getFinishedAt()));
            } else if (up.getStartedAt() != null) {
                inProgressUnits.add(new StudentUnitProgress(up.getUnit(), up.getStartedAt(), null));
            }
        }
        finishedUnits.sort(Comparator.comparingInt(sup -> sup.unit().getRunningNumber()));
        inProgressUnits.sort(Comparator.comparingInt(sup -> sup.unit().getRunningNumber()));

        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemoWithTest(student, course.getId());
        List<StudentTestSitting> testHistory = new ArrayList<>();
        for (TestRegistration tr : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            testHistory.add(new StudentTestSitting(tr.getTest(), tr.getTestDate(), result));
        }
        testHistory.sort(Comparator.comparing(s -> s.testDate().getScheduledAt()));

        return new StudentDetail(stats, courseRunCount, courseRuns, finishedUnits, inProgressUnits, testHistory);
    }

    // =========================================================================
    // Next not-yet-passed test
    // =========================================================================

    // The lowest-numbered test in the course for which the user has no recorded
    // passing result (attended + passed). A failed, missed, or ungraded test still
    // counts as "not yet passed". Empty if every test has a passing result.
    public Optional<Test> nextNotYetPassedTest(Course course, User user) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, course.getId());

        Set<Long> passedTestIds = new HashSet<>();
        for (TestRegistration reg : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(reg).orElse(null);
            if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                passedTestIds.add(reg.getTest().getId());
            }
        }

        for (Test test : tests) {
            if (!passedTestIds.contains(test.getId())) {
                return Optional.of(test);
            }
        }
        return Optional.empty();
    }
}
