package de.pacer.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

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
        // Attendance is authoritative: a result the student did not attend (an
        // absence, or a contradictory graded-but-not-attended record) is treated
        // as not taken — not yet due before the due date, overdue after it.
        if (registration == null || (result != null && !result.isAttended())) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        // Registered and attended but with no pass/fail decision recorded yet:
        // awaiting a grade — never failed and never overdue.
        if (result == null || result.getPassed() == null) {
            return TestStatus.REGISTERED;
        }
        if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
        return TestStatus.FAILED;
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
            int failedTests,
            Unit nextUnit,
            Test nextTest,
            ParticipantStatus status,
            int courseRuns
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

        List<ParticipantOverviewRow> rows = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            if (user.isStaff()) continue;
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

            // Test figures aggregated by test number across every run the participant is
            // enrolled in: a pass in any run counts as passed for that test. Results
            // recorded through Demo runs never contribute to any figure.
            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
            Map<Long, TestRegistration> passedByTestId = new HashMap<>();
            Map<Long, TestRegistration> failedByTestId = new HashMap<>();
            Map<Long, TestRegistration> anyRegistrationByTestId = new HashMap<>();
            for (TestRegistration tr : registrations) {
                if ("demo".equalsIgnoreCase(tr.getTestDate().getCourseRun().getStatus())) continue;
                Long testId = tr.getTest().getId();
                anyRegistrationByTestId.putIfAbsent(testId, tr);
                // Only attended results decide pass/fail: an absence is not a failure,
                // and a grade without recorded attendance is not an outcome.
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent() && result.get().isAttended()) {
                    if (Boolean.TRUE.equals(result.get().getPassed())) passedByTestId.put(testId, tr);
                    else if (Boolean.FALSE.equals(result.get().getPassed())) failedByTestId.put(testId, tr);
                }
            }
            int registered = anyRegistrationByTestId.size();
            int passed = passedByTestId.size();
            int failed = 0;
            for (Long testId : failedByTestId.keySet()) {
                if (!passedByTestId.containsKey(testId)) failed++;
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
                TestRegistration reg = passedByTestId.getOrDefault(test.getId(),
                        failedByTestId.getOrDefault(test.getId(), anyRegistrationByTestId.get(test.getId())));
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

            Unit nextUnit = null;
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (up == null || up.getFinishedAt() == null) {
                    nextUnit = unit;
                    break;
                }
            }

            Test nextTest = null;
            for (Test test : tests) {
                if (!passedByTestId.containsKey(test.getId())) {
                    nextTest = test;
                    break;
                }
            }

            int courseRuns = (int) courseRunEnrollmentRepository
                    .findByUserAndCourseId(user, course.getId()).stream()
                    .filter(e -> !"demo".equalsIgnoreCase(e.getCourseRun().getStatus()))
                    .count();

            rows.add(new ParticipantOverviewRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, failed, nextUnit, nextTest, overall,
                    courseRuns));
        }
        return rows;
    }

    // =========================================================================
    // Run overview (per-run management page)
    // =========================================================================

    // Per-student figures over the student's whole history in the course. openFailures
    // and daysSinceLastAttended are null when not applicable (no next test / never
    // attended) so the view can render a non-numeric placeholder.
    public record RunOverviewRow(
            User user,
            int courseRuns,
            int unitsCompleted,
            int totalUnits,
            int testsPassed,
            ParticipantStatus status,
            int testFailures,
            Integer openFailures,
            Test nextTest,
            Integer daysSinceLastAttended,
            boolean registeredAhead
    ) {}

    public record NextTestSummary(Test test, int upNext, int secondOrLaterTry) {}

    public record RunOverview(List<RunOverviewRow> participants, List<NextTestSummary> nextTests) {}

    @Transactional(readOnly = true)
    public RunOverview getRunOverview(Course course, List<de.pacer.domain.CourseUser> roster) {
        List<ParticipantOverviewRow> base = getInstructorOverview(course, roster);
        LocalDateTime now = LocalDateTime.now();
        LocalDate today = now.atZone(BERLIN).toLocalDate();

        List<RunOverviewRow> rows = new ArrayList<>();
        for (ParticipantOverviewRow p : base) {
            User user = p.user();
            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, course.getId());

            int totalFailedSittings = 0;
            int failedOfNextTest = 0;
            LocalDate lastAttended = null;
            boolean registeredAhead = false;
            boolean hasNextTest = p.nextTest() != null;
            for (TestRegistration tr : registrations) {
                TestDate date = tr.getTestDate();
                if ("demo".equalsIgnoreCase(date.getCourseRun().getStatus())) continue;
                LocalDateTime scheduledAt = date.getScheduledAt();
                if (scheduledAt != null && scheduledAt.isAfter(now)) registeredAhead = true;
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent() && result.get().isAttended()) {
                    // A failed sitting: attended and graded as failing.
                    if (Boolean.FALSE.equals(result.get().getPassed())) {
                        totalFailedSittings++;
                        if (hasNextTest && p.nextTest().getId().equals(tr.getTest().getId())) {
                            failedOfNextTest++;
                        }
                    }
                    LocalDate attendedOn = scheduledAt != null ? scheduledAt.toLocalDate() : null;
                    if (attendedOn != null && (lastAttended == null || attendedOn.isAfter(lastAttended))) {
                        lastAttended = attendedOn;
                    }
                }
            }

            rows.add(new RunOverviewRow(p.user(), p.courseRuns(), p.unitsCompleted(), p.totalUnits(),
                    p.testsPassed(), p.status(), totalFailedSittings,
                    hasNextTest ? failedOfNextTest : null,
                    p.nextTest(),
                    lastAttended != null ? (int) java.time.temporal.ChronoUnit.DAYS.between(lastAttended, today) : null,
                    registeredAhead));
        }

        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<NextTestSummary> summary = new ArrayList<>();
        for (Test test : tests) {
            int upNext = 0;
            int secondOrLater = 0;
            for (RunOverviewRow row : rows) {
                if (row.nextTest() != null && row.nextTest().getId().equals(test.getId())) {
                    upNext++;
                    if (row.openFailures() != null && row.openFailures() > 0) secondOrLater++;
                }
            }
            summary.add(new NextTestSummary(test, upNext, secondOrLater));
        }
        return new RunOverview(rows, summary);
    }
}
