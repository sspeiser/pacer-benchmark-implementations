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

    // Demo runs are for non-genuine accounts and never extend a participant's
    // projected schedule: enrolling someone in a Demo run must change no real
    // run's figures, including the schedule-derived statuses.
    private List<CourseRun> loadEnrolledRuns(User user, Course course) {
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId());
        return enrollments.stream()
                .sorted(Comparator.comparingInt(CourseRunEnrollment::getSequence))
                .map(CourseRunEnrollment::getCourseRun)
                .filter(run -> !"demo".equals(run.getStatus()))
                .toList();
    }

    // One aggregated outcome per test number (test id): the registration it was
    // recorded for, and the result that counts for it.
    public record TestOutcome(TestRegistration registration, TestResult result) {}

    /**
     * A participant's course progress: their test results aggregated by test
     * number across every run of the course, excluding Demo runs. A result in
     * one run and a result in another both count toward the same progress — a
     * passed result for a test number wins over a failed one. Only attended
     * results count: a recorded absence is a test not taken, and a test whose
     * only records are absences has no outcome here (reported like a test the
     * participant never registered for).
     */
    public Map<Long, TestOutcome> testOutcomesByTestId(User user, Course course) {
        Map<Long, List<TestRegistration>> byTestId = new LinkedHashMap<>();
        for (TestRegistration tr : testRegistrationRepository.findNonDemoByUserAndCourseId(user, course.getId())) {
            byTestId.computeIfAbsent(tr.getTest().getId(), k -> new ArrayList<>()).add(tr);
        }
        Map<Long, TestOutcome> outcomes = new HashMap<>();
        for (Map.Entry<Long, List<TestRegistration>> entry : byTestId.entrySet()) {
            TestOutcome passed = null, failed = null, awaiting = null;
            for (TestRegistration tr : entry.getValue()) {
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (result == null) {
                    if (awaiting == null) awaiting = new TestOutcome(tr, null);
                    continue;
                }
                if (!result.isAttended()) continue;
                if (Boolean.TRUE.equals(result.getPassed())) {
                    if (passed == null) passed = new TestOutcome(tr, result);
                } else if (Boolean.FALSE.equals(result.getPassed())) {
                    if (failed == null) failed = new TestOutcome(tr, result);
                } else if (awaiting == null) {
                    // Attended, but no pass/fail recorded yet — awaiting a grade.
                    awaiting = new TestOutcome(tr, result);
                }
            }
            if (passed != null) {
                outcomes.put(entry.getKey(), passed);
            } else if (failed != null) {
                outcomes.put(entry.getKey(), failed);
            } else if (awaiting != null) {
                // Registered or attended, no pass/fail yet — keep the registration.
                outcomes.put(entry.getKey(), awaiting);
            }
            // Otherwise only recorded absences: treated as a test not taken.
        }
        return outcomes;
    }

    /**
     * A participant's next not-yet-passed test: the lowest-numbered test of the
     * course for which they have no passing result (attended and graded as
     * passed). A failed, missed, or ungraded result does not count as passed, so
     * such a test still qualifies. Empty if they have a passing result for every
     * test of the course.
     */
    public Optional<Test> nextNotYetPassedTest(User user, Course course) {
        Set<Long> passedTestIds = new HashSet<>();
        for (TestRegistration tr : testRegistrationRepository.findByUserAndCourseId(user, course.getId())) {
            testResultRepository.findByTestRegistration(tr).ifPresent(result -> {
                if (result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                    passedTestIds.add(tr.getTest().getId());
                }
            });
        }
        for (Test test : testRepository.findByCourseOrderByRunningNumber(course)) {
            if (!passedTestIds.contains(test.getId())) {
                return Optional.of(test);
            }
        }
        return Optional.empty();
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

    // Failed means attended AND graded as fail — in no other case. A recorded
    // absence is a test not taken (not yet due / overdue, never failed or
    // passed). Registered or attended but no pass/fail recorded is awaiting a
    // grade — never failed and never overdue, even past the due date.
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
            ParticipantStatus status
    ) {}

    // One row per participant of a single course run's roster. Same figures as
    // the course-wide overview, plus the figures the run overview needs, all over
    // the participant's whole course history: test failures (total failed
    // sittings), open failures (failed sittings of their next test — null when
    // they have passed every test), days since last attended (null when they have
    // never attended a test) and whether a registration is due on a future date.
    // courseRuns is the participant's number of (non-Demo) enrollments across the
    // course — the same value on every run's overview, per "Course runs".
    public record RunParticipantRow(
            User user,
            int courseRuns,
            int unitsCompleted,
            int totalUnits,
            int testsCompleted,
            int totalTests,
            int testFailures,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean registeredAhead,
            ParticipantStatus status
    ) {}

    // One row of the run overview's next-test summary: how many of this run's
    // participants have this test as their next test, and of those how many have
    // already failed it (so they are on a second-or-later try).
    public record NextTestSummaryRow(Test test, int upNext, int secondOrLaterTry) {}

    public record RunOverview(List<RunParticipantRow> rows, List<NextTestSummaryRow> nextTestSummary) {}

    public RunOverview getRunOverview(Course course, List<User> participants, Map<Long, String> paceByUserId) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        int totalTests = tests.size();
        LocalDateTime now = LocalDateTime.now();

        List<RunParticipantRow> rows = new ArrayList<>();
        Map<Long, Integer> upNextByTestId = new HashMap<>();
        Map<Long, Integer> secondTryByTestId = new HashMap<>();
        for (User user : participants) {
            String pace = paceByUserId.getOrDefault(user.getId(), "normal");

            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            int unitsCompleted = 0;
            for (UnitProgress up : unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId())) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getFinishedAt() != null) unitsCompleted++;
            }

            // Course progress: results aggregated by test number across every run
            // the participant is enrolled in (Demo runs excluded), so the figures
            // read the same on every run's overview and survive a move.
            Map<Long, TestOutcome> outcomes = testOutcomesByTestId(user, course);
            int testsCompleted = 0;
            for (Test test : tests) {
                TestOutcome outcome = outcomes.get(test.getId());
                if (outcome != null && outcome.result() != null && Boolean.TRUE.equals(outcome.result().getPassed())) {
                    testsCompleted++;
                }
            }

            // Per-test figures over the participant's whole course history (the
            // next test is still needed for the open-failures figure and the
            // summary, even though it is no longer shown as a column).
            TestFacts facts = computeTestFacts(user, course);
            if (facts.nextTest() != null) {
                upNextByTestId.merge(facts.nextTest().getId(), 1, Integer::sum);
                if (facts.failedSittingsByTestId().getOrDefault(facts.nextTest().getId(), 0) > 0) {
                    secondTryByTestId.merge(facts.nextTest().getId(), 1, Integer::sum);
                }
            }

            // "Course runs": how many (non-Demo) runs of this course the
            // participant is enrolled in — independent of which run's overview is open.
            int courseRuns = 0;
            for (CourseRunEnrollment enrollment : courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId())) {
                if (!"demo".equals(enrollment.getCourseRun().getStatus())) courseRuns++;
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
                TestOutcome outcome = outcomes.get(test.getId());
                TestRegistration reg = outcome == null ? null : outcome.registration();
                TestResult result = outcome == null ? null : outcome.result();
                TestStatus status = calculateTestStatus(reg, result, testSchedule.get(test.getId()), now);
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

            Integer daysSinceLastAttended = null;
            if (facts.lastAttendedAt() != null) {
                daysSinceLastAttended = (int) ChronoUnit.DAYS.between(
                        facts.lastAttendedAt().toLocalDate(), LocalDate.now(BERLIN));
            }

            rows.add(new RunParticipantRow(user, courseRuns, unitsCompleted, totalUnits,
                    testsCompleted, totalTests, facts.totalFailedSittings(),
                    facts.nextTest() == null ? null
                            : facts.failedSittingsByTestId().getOrDefault(facts.nextTest().getId(), 0),
                    daysSinceLastAttended, facts.registeredAhead(), overall));
        }

        // Every test of the course appears, including those nobody is heading into.
        List<NextTestSummaryRow> summary = new ArrayList<>();
        for (Test test : tests) {
            summary.add(new NextTestSummaryRow(test,
                    upNextByTestId.getOrDefault(test.getId(), 0),
                    secondTryByTestId.getOrDefault(test.getId(), 0)));
        }
        return new RunOverview(rows, summary);
    }

    // A participant's test figures over their whole course history (Demo runs
    // excluded, like the course-wide figures on this page): their next not-yet-
    // passed test, their total failed sittings (attended and graded failing — a
    // failure that was later passed still counts), the failed sittings of each
    // test, the date of the last test they attended, and whether any
    // registration of theirs is on a future date.
    private record TestFacts(
            Test nextTest,
            int totalFailedSittings,
            Map<Long, Integer> failedSittingsByTestId,
            LocalDateTime lastAttendedAt,
            boolean registeredAhead
    ) {}

    private TestFacts computeTestFacts(User user, Course course) {
        Test nextTest = nextNotYetPassedTest(user, course).orElse(null);
        int totalFailedSittings = 0;
        Map<Long, Integer> failedSittingsByTestId = new HashMap<>();
        LocalDateTime lastAttendedAt = null;
        boolean registeredAhead = false;
        LocalDateTime now = LocalDateTime.now();
        for (TestRegistration tr : testRegistrationRepository.findNonDemoByUserAndCourseId(user, course.getId())) {
            LocalDateTime scheduledAt = tr.getTestDate().getScheduledAt();
            if (scheduledAt != null && scheduledAt.isAfter(now)) {
                registeredAhead = true;
            }
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (result == null || !result.isAttended()) continue;
            if (lastAttendedAt == null || (scheduledAt != null && scheduledAt.isAfter(lastAttendedAt))) {
                lastAttendedAt = scheduledAt;
            }
            if (Boolean.FALSE.equals(result.getPassed())) {
                totalFailedSittings++;
                failedSittingsByTestId.merge(tr.getTest().getId(), 1, Integer::sum);
            }
        }
        return new TestFacts(nextTest, totalFailedSittings, failedSittingsByTestId, lastAttendedAt, registeredAhead);
    }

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

            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
            Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
            int registered = registrations.size();
            int passed = 0;
            for (TestRegistration tr : registrations) {
                registrationByTestId.put(tr.getTest().getId(), tr);
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                // A pass counts only when recorded for an attended test — a
                // result without attendance is a test not taken.
                if (result.isPresent() && result.get().isAttended() && Boolean.TRUE.equals(result.get().getPassed())) passed++;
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
                TestRegistration reg = registrationByTestId.get(test.getId());
                TestResult result = reg == null ? null : testResultRepository.findByTestRegistration(reg).orElse(null);
                TestStatus status = calculateTestStatus(reg, result, testSchedule.get(test.getId()), now);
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
                    goalsAchieved, totalGoals, registered, passed, overall));
        }
        return rows;
    }
}
