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
        boolean overdue = dueDate != null && now.isAfter(dueDate);
        if (registration == null) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        // Attendance is authoritative. An absent student did not take the test,
        // even if a contradictory pass/fail value happens to be stored.
        if (result != null && !result.isAttended()) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        if (result != null) {
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;
        }
        // Registration, attendance, and a score do not imply a grading decision.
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
            int totalTests,
            String nextUnit,
            String nextTest,
            ParticipantStatus status
    ) {}

    /** Additional whole-course-history metrics shown only on a course run overview. */
    public record RunParticipantOverviewRow(
            ParticipantOverviewRow progress,
            int testFailures,
            Integer openFailures,
            Long daysSinceLastAttended,
            boolean registeredAhead,
            Test nextTest
    ) {
        public User user() { return progress.user(); }
        public int courseRuns() { return progress.courseRuns(); }
        public int unitsCompleted() { return progress.unitsCompleted(); }
        public int totalUnits() { return progress.totalUnits(); }
        public int testsPassed() { return progress.testsPassed(); }
        public int totalTests() { return progress.totalTests(); }
        public ParticipantStatus status() { return progress.status(); }
    }

    public record NextTestSummaryRow(Test test, int upNext, int secondOrLaterTry) {}

    public record RunOverview(List<RunParticipantOverviewRow> participants,
                              List<NextTestSummaryRow> nextTestSummary) {}

    /** One course-level test state, collapsed across all non-Demo run attempts. */
    public record AggregatedTestProgress(TestRegistration registration, TestResult result) {}

    public Map<Long, AggregatedTestProgress> aggregateTestProgress(User user, Course course) {
        Map<Long, AggregatedTestProgress> progress = new HashMap<>();
        for (TestRegistration registration : testRegistrationRepository.findByUserAndCourseId(user, course.getId())) {
            CourseRun run = registration.getTestDate().getCourseRun();
            if ("demo".equalsIgnoreCase(run.getStatus())) continue;

            TestResult result = testResultRepository.findByTestRegistration(registration).orElse(null);
            Long testId = registration.getTest().getId();
            AggregatedTestProgress current = progress.get(testId);
            if (current == null || isBetterResult(result, current.result())) {
                progress.put(testId, new AggregatedTestProgress(registration, result));
            }
        }
        return progress;
    }

    // Prefer an attended, graded attempt when collapsing attempts. Outcomes on an
    // absent result are not valid passes or failures and must not outrank one.
    private boolean isBetterResult(TestResult candidate, TestResult current) {
        return resultRank(candidate) > resultRank(current);
    }

    private int resultRank(TestResult result) {
        if (result == null) return 1;
        if (!result.isAttended()) return 0;
        if (Boolean.TRUE.equals(result.getPassed())) return 4;
        if (Boolean.FALSE.equals(result.getPassed())) return 3;
        return 2;
    }

    /**
     * Builds the run-management metrics. Attempts are read across every progression
     * run in the course, rather than only the run whose participants are displayed.
     */
    public RunOverview getRunOverview(Course course, List<CourseUser> participants) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<ParticipantOverviewRow> progressRows = getInstructorOverview(course, participants);
        Map<Long, ParticipantOverviewRow> progressByUser = progressRows.stream()
                .collect(Collectors.toMap(row -> row.user().getId(), row -> row));

        Map<Long, Integer> upNext = new HashMap<>();
        Map<Long, Integer> retries = new HashMap<>();
        List<RunParticipantOverviewRow> rows = new ArrayList<>();
        LocalDateTime now = LocalDateTime.now();

        for (CourseUser participant : participants) {
            User user = participant.getUser();
            List<TestRegistration> registrations = testRegistrationRepository
                    .findByUserAndCourseId(user, course.getId()).stream()
                    .filter(registration -> !"demo".equalsIgnoreCase(
                            registration.getTestDate().getCourseRun().getStatus()))
                    .toList();

            Set<Long> passedTestIds = new HashSet<>();
            Map<Long, Integer> failuresByTest = new HashMap<>();
            int totalFailures = 0;
            LocalDateTime lastAttended = null;
            boolean registeredAhead = false;

            for (TestRegistration registration : registrations) {
                if (registration.getTestDate().getScheduledAt().isAfter(now)) {
                    registeredAhead = true;
                }
                TestResult result = testResultRepository.findByTestRegistration(registration).orElse(null);
                if (result == null || !result.isAttended()) continue;

                LocalDateTime attendedAt = registration.getTestDate().getScheduledAt();
                if (lastAttended == null || attendedAt.isAfter(lastAttended)) {
                    lastAttended = attendedAt;
                }
                if (Boolean.TRUE.equals(result.getPassed())) {
                    passedTestIds.add(registration.getTest().getId());
                } else if (Boolean.FALSE.equals(result.getPassed())) {
                    totalFailures++;
                    failuresByTest.merge(registration.getTest().getId(), 1, Integer::sum);
                }
            }

            Test nextTest = tests.stream()
                    .filter(test -> !passedTestIds.contains(test.getId()))
                    .findFirst().orElse(null);
            Integer openFailures = nextTest == null ? null : failuresByTest.getOrDefault(nextTest.getId(), 0);
            Long daysSinceLastAttended = lastAttended == null ? null
                    : java.time.temporal.ChronoUnit.DAYS.between(lastAttended.toLocalDate(), now.toLocalDate());

            if (nextTest != null) {
                upNext.merge(nextTest.getId(), 1, Integer::sum);
                if (openFailures > 0) retries.merge(nextTest.getId(), 1, Integer::sum);
            }
            rows.add(new RunParticipantOverviewRow(progressByUser.get(user.getId()), totalFailures,
                    openFailures, daysSinceLastAttended, registeredAhead, nextTest));
        }

        List<NextTestSummaryRow> summary = tests.stream()
                .map(test -> new NextTestSummaryRow(test, upNext.getOrDefault(test.getId(), 0),
                        retries.getOrDefault(test.getId(), 0)))
                .toList();
        return new RunOverview(rows, summary);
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

            Map<Long, AggregatedTestProgress> testProgress = aggregateTestProgress(user, course);
            Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
            int registered = testProgress.size();
            int passed = 0, failed = 0;
            for (Map.Entry<Long, AggregatedTestProgress> entry : testProgress.entrySet()) {
                registrationByTestId.put(entry.getKey(), entry.getValue().registration());
                TestResult result = entry.getValue().result();
                if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) passed++;
                if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) failed++;
            }

            String nextUnit = units.stream()
                    .filter(unit -> {
                        UnitProgress progress = progressByUnitId.get(unit.getId());
                        return progress == null || progress.getFinishedAt() == null;
                    })
                    .map(Unit::getTitle).findFirst().orElse("—");
            String nextTest = tests.stream()
                    .filter(test -> {
                        AggregatedTestProgress progress = testProgress.get(test.getId());
                        return progress == null || progress.result() == null
                                || !progress.result().isAttended()
                                || !Boolean.TRUE.equals(progress.result().getPassed());
                    })
                    .map(Test::getTitle).findFirst().orElse("—");

            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                AggregatedTestProgress progress = testProgress.get(test.getId());
                TestRegistration reg = progress == null ? null : progress.registration();
                TestResult result = progress == null ? null : progress.result();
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

            int courseRuns = (int) courseRunEnrollmentRepository.countProgressionRuns(user, course.getId());
            rows.add(new ParticipantOverviewRow(user, courseRuns, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, failed, tests.size(), nextUnit, nextTest, overall));
        }
        return rows;
    }
}
