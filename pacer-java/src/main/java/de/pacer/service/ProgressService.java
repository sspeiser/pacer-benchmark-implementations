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
        NOT_REGISTERED, REGISTERED, PASSED, FAILED, OVERDUE;

        public String cssClass() {
            return switch (this) {
                case NOT_REGISTERED -> "grey";
                case REGISTERED -> "registered";
                case PASSED -> "passed";
                case FAILED, OVERDUE -> "red";
            };
        }

        public String label() {
            return switch (this) {
                case NOT_REGISTERED -> "Not yet due";
                case REGISTERED -> "Pending grade";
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

    // A test is Failed only when the student attended and a failing result was
    // recorded. A recorded absence means the test was not taken: not yet due
    // until the due date, overdue after it. Registered/attended with no pass-or-fail
    // recorded is awaiting a grade — never failed, never overdue (a bare score is
    // not a pass-or-fail decision).
    public TestStatus calculateTestStatus(TestRegistration registration, boolean notTaken,
                                          TestResult result, LocalDateTime dueDate, LocalDateTime now) {
        if (registration == null || notTaken) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        if (result != null) {
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;
        }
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
            int courseRuns,
            String pace,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int goalsAchieved,
            int totalGoals,
            int testsRegistered,
            int testsPassed,
            int testsFailed,
            int inconsistentResults,
            String nextUnit,
            String nextTest,
            ParticipantStatus status
    ) {}

    /**
     * A participant's test progress for one test, aggregated by test number
     * across every course run they were enrolled in. A Demo-run registration
     * never contributes. "Passed" wins over "failed" for the same test number.
     */
    public record TestAggregate(
            Test test,
            boolean registered,
            boolean passed,
            boolean failed,
            boolean notTaken,
            boolean inconsistent,
            TestRegistration anyRegistration,
            TestResult result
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

            // Test results aggregated by test number across every run the user was
            // enrolled in (Demo-run registrations excluded) — see TestAggregate.
            List<TestAggregate> aggregates = aggregateTestProgress(user, course);
            Map<Long, TestAggregate> aggregateByTestId = new HashMap<>();
            int registered = 0;
            int passed = 0;
            int failed = 0;
            int inconsistentResults = 0;
            for (TestAggregate agg : aggregates) {
                aggregateByTestId.put(agg.test().getId(), agg);
                if (agg.registered()) registered++;
                if (agg.passed()) passed++;
                else if (agg.failed()) failed++;
                if (agg.inconsistent()) inconsistentResults++;
            }

            // Course runs enrolled in (Demo runs excluded from the count).
            int courseRuns = (int) courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId()).stream()
                    .filter(e -> !"demo".equals(e.getCourseRun().getStatus()))
                    .count();

            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            String nextUnit = null;
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (nextUnit == null && (up == null || up.getFinishedAt() == null)) {
                    nextUnit = unit.getRunningNumber() + ". " + unit.getTitle();
                }
                UnitStatus status = calculateUnitStatus(up, unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            String nextTest = null;
            for (Test test : tests) {
                TestAggregate agg = aggregateByTestId.get(test.getId());
                TestRegistration reg = agg != null && agg.registered() ? agg.anyRegistration() : null;
                TestResult result = agg != null ? agg.result() : null;
                if (nextTest == null && result == null) {
                    nextTest = test.getRunningNumber() + ". " + test.getTitle();
                }
                TestStatus status = calculateTestStatus(reg, agg != null && agg.notTaken(), result, testSchedule.get(test.getId()), now);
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

            rows.add(new ParticipantOverviewRow(user, courseRuns, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, failed, inconsistentResults, nextUnit, nextTest, overall));
        }
        return rows;
    }

    // =========================================================================
    // Student detail (read-only)
    // =========================================================================

    public record StudentRunRow(CourseRun run, int sequence) {}

    public record TestSittingRow(TestRegistration registration, TestResult result) {}

    public record StudentDetail(
            User user,
            String pace,
            ParticipantOverviewRow overview,
            RunParticipantMetrics metrics,
            List<StudentRunRow> runs,
            List<UnitProgress> finishedUnits,
            List<UnitProgress> inProgressUnits,
            List<TestSittingRow> sittings
    ) {}

    /**
     * Everything a read-only student detail page needs, over the student's whole
     * history in the course (Demo-run registrations contribute nothing — same as
     * the run overview). Nothing here changes any data.
     */
    public StudentDetail buildStudentDetail(Course course, de.pacer.domain.CourseUser participant, User user) {
        ParticipantOverviewRow overview = getInstructorOverview(course, List.of(participant)).get(0);
        RunParticipantMetrics metrics = getRunOverview(course, List.of(participant)).metrics().get(0);

        List<StudentRunRow> runs = courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId()).stream()
                .sorted(Comparator.comparingInt(CourseRunEnrollment::getSequence))
                .map(e -> new StudentRunRow(e.getCourseRun(), e.getSequence()))
                .toList();

        List<UnitProgress> finished = new ArrayList<>();
        List<UnitProgress> inProgress = new ArrayList<>();
        for (UnitProgress up : unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId())) {
            if (up.getFinishedAt() != null) finished.add(up);
            else if (up.getStartedAt() != null) inProgress.add(up);
        }
        finishersByUnitOrder(finished);
        finishersByUnitOrder(inProgress);

        List<TestSittingRow> sittings = testRegistrationRepository.findWithTestByUserAndCourseId(user, course.getId()).stream()
                .filter(tr -> !"demo".equals(tr.getTestDate().getCourseRun().getStatus()))
                .sorted(Comparator
                        .comparingInt((TestRegistration tr) -> tr.getTest().getRunningNumber())
                        .thenComparing(tr -> tr.getTestDate().getScheduledAt(),
                                Comparator.nullsFirst(Comparator.naturalOrder())))
                .map(tr -> new TestSittingRow(tr, testResultRepository.findByTestRegistration(tr).orElse(null)))
                .toList();

        return new StudentDetail(user, participant.getPace(), overview, metrics,
                runs, finished, inProgress, sittings);
    }

    private void finishersByUnitOrder(List<UnitProgress> list) {
        list.sort(Comparator.comparingInt(up -> up.getUnit().getRunningNumber()));
    }

    /**
     * A participant's per-run metrics, computed over their whole history in the
     * course (Demo-run registrations contribute nothing):
     * - totalFailedSittings: all attended sittings graded as failing;
     * - openFailures: the failed sittings of their next test (null when they have none);
     * - daysSinceLastAttended: whole days since the most recent attended test
     *   (null when they have never attended one);
     * - registeredAhead: whether any registration is for a test date still in the future;
     * - nextTest: their next not-yet-passed test (null when they have passed everything).
     */
    public record RunParticipantMetrics(
            Test nextTest,
            int totalFailedSittings,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean registeredAhead
    ) {}

    public record NextTestSummaryRow(Test test, int upNext, int secondPlusTry) {}

    public record RunOverviewData(List<RunParticipantMetrics> metrics, List<NextTestSummaryRow> summary) {}

    /**
     * Per-participant metrics plus, below the participant table, the per-test summary:
     * for every course test, how many of the run's participants have it up next and
     * how many of those have at least one failed sitting of it.
     */
    public RunOverviewData getRunOverview(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Map<Long, Integer> upNext = new LinkedHashMap<>();
        Map<Long, Integer> secondPlus = new LinkedHashMap<>();
        for (Test t : tests) {
            upNext.put(t.getId(), 0);
            secondPlus.put(t.getId(), 0);
        }

        List<RunParticipantMetrics> metrics = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            Map<Long, Integer> failedByTest = countFailedSittingsByTest(user, course);
            Test next = nextNotPassedTest(user, course);

            if (next != null) {
                upNext.merge(next.getId(), 1, Integer::sum);
                int ofNext = failedByTest.getOrDefault(next.getId(), 0);
                if (ofNext >= 1) secondPlus.merge(next.getId(), 1, Integer::sum);
            }

            int total = failedByTest.values().stream().mapToInt(Integer::intValue).sum();
            Integer open = next == null ? null : failedByTest.getOrDefault(next.getId(), 0);
            LocalDateTime lastAttended = null;
            boolean registeredAhead = false;
            LocalDateTime now = LocalDateTime.now();
            for (TestRegistration tr : testRegistrationRepository.findByUserAndCourseId(user, course.getId())) {
                TestDate testDate = tr.getTestDate();
                if ("demo".equals(testDate.getCourseRun().getStatus())) continue;
                LocalDateTime scheduled = testDate.getScheduledAt();
                if (scheduled != null && scheduled.isAfter(now)) registeredAhead = true;
                TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (r != null && r.isAttended() && scheduled != null
                        && (lastAttended == null || scheduled.isAfter(lastAttended))) {
                    lastAttended = scheduled;
                }
            }
            Integer days = null;
            if (lastAttended != null) {
                long wholeDays = ChronoUnit.DAYS.between(lastAttended.toLocalDate(), LocalDate.now(BERLIN));
                if (wholeDays >= 0) days = (int) wholeDays;
            }

            metrics.add(new RunParticipantMetrics(next, total, open, days, registeredAhead));
        }

        List<NextTestSummaryRow> summary = new ArrayList<>();
        for (Test t : tests) {
            summary.add(new NextTestSummaryRow(t, upNext.get(t.getId()), secondPlus.get(t.getId())));
        }

        return new RunOverviewData(metrics, summary);
    }

    /**
     * A participant's failed sittings per course test: every registration (across
     * every course run they were enrolled in, Demo runs excluded) where they
     * attended and the result was graded as failing. Failing the same test twice
     * counts as two.
     */
    private Map<Long, Integer> countFailedSittingsByTest(User user, Course course) {
        Map<Long, Integer> failedByTest = new HashMap<>();
        for (TestRegistration tr : testRegistrationRepository.findByUserAndCourseId(user, course.getId())) {
            if ("demo".equals(tr.getTestDate().getCourseRun().getStatus())) continue;
            TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (r != null && r.isAttended() && Boolean.FALSE.equals(r.getPassed())) {
                failedByTest.merge(tr.getTest().getId(), 1, Integer::sum);
            }
        }
        return failedByTest;
    }

    /**
     * The participant's next not-yet-passed test: the lowest-numbered course test
     * for which they have no recorded passing result (attended and graded as passed).
     * Failed, missed, registered-for or ungraded tests still count as not passed.
     * Returns null when the participant has a passing result for every test.
     */
    public Test nextNotPassedTest(User user, Course course) {
        for (TestAggregate agg : aggregateTestProgress(user, course)) {
            if (!agg.passed()) return agg.test();
        }
        return null;
    }

    /**
     * The participant's course test progress: one entry per course test, aggregating
     * the user's registrations and results by test number across every course run
     * (Demo-run registrations contribute nothing).
     */
    public List<TestAggregate> aggregateTestProgress(User user, Course course) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<TestRegistration> relevant = new ArrayList<>();
        for (TestRegistration tr : testRegistrationRepository.findByUserAndCourseId(user, course.getId())) {
            if ("demo".equals(tr.getTestDate().getCourseRun().getStatus())) continue;
            relevant.add(tr);
        }

        Map<Long, List<TestRegistration>> byTestId = new HashMap<>();
        for (TestRegistration tr : relevant) {
            byTestId.computeIfAbsent(tr.getTest().getId(), k -> new ArrayList<>()).add(tr);
        }

        List<TestAggregate> aggregates = new ArrayList<>();
        for (Test test : tests) {
            List<TestRegistration> regs = byTestId.get(test.getId());
            if (regs == null || regs.isEmpty()) {
                aggregates.add(new TestAggregate(test, false, false, false, false, false, null, null));
                continue;
            }
            boolean passed = false;
            boolean failed = false;
            boolean anyAbsent = false;
            boolean inconsistent = false;
            TestResult passedResult = null;
            TestResult failedResult = null;
            TestRegistration noResult = null;
            for (TestRegistration reg : regs) {
                TestResult r = testResultRepository.findByTestRegistration(reg).orElse(null);
                if (r == null) {
                    if (noResult == null) noResult = reg;
                    continue;
                }
                if (!r.isAttended()) {
                    // Absence is reported as the test not being taken; an outcome
                    // recorded without attendance is a data-quality signal.
                    anyAbsent = true;
                    if (r.getPassed() != null) inconsistent = true;
                    continue;
                }
                if (Boolean.TRUE.equals(r.getPassed())) {
                    passed = true;
                    if (passedResult == null) passedResult = r;
                } else if (Boolean.FALSE.equals(r.getPassed())) {
                    failed = true;
                    if (failedResult == null) failedResult = r;
                }
            }
            // Reported as not taken (not yet due / overdue) only when no attended
            // pass-or-fail outcome exists for the test.
            boolean notTaken = anyAbsent && !(passed || failed);
            // Prefer the registration without a result (used for the unregister
            // action); fall back to the first one otherwise.
            TestRegistration any = noResult != null ? noResult : regs.get(0);
            TestResult result = passed && passedResult != null ? passedResult
                    : (failed && failedResult != null ? failedResult : null);
            aggregates.add(new TestAggregate(test, true, passed, failed, notTaken, inconsistent, any, result));
        }
        return aggregates;
    }
}
