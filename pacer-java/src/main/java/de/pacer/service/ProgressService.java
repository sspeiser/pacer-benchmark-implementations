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

    /** Returns the lowest-numbered test for which the user has no recorded passing result. */
    public Optional<Test> findNextNotYetPassedTest(User user, Course course) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        for (Test test : tests) {
            // A pass is attendance AND passed=true
            boolean passed = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId())
                    .stream()
                    .filter(tr -> tr.getTest().getId().equals(test.getId()))
                    .map(tr -> testResultRepository.findByTestRegistration(tr))
                    .flatMap(java.util.Optional::stream)
                    .anyMatch(res -> res.isAttended() && Boolean.TRUE.equals(res.getPassed()));

            if (!passed) return Optional.of(test);
        }
        return Optional.empty();
    }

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
        // 1. Attendance is authoritative (Requirement 2).
        // If never registered OR explicitly recorded as absent...
        if (registration == null || (result != null && !result.isAttended())) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }

        // 2. Not-yet-graded is neither failure nor overdue (Requirement 3).
        // We are here if registered AND not absent.
        if (result == null || result.getPassed() == null) {
            return TestStatus.REGISTERED;
        }

        // 3. Now we have a record with attendance and a pass/fail outcome (Requirement 1 & 4).
        if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
        if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;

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
            int courseRunCount,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int goalsAchieved,
            int totalGoals,
            int testsRegistered,
            int testsPassed,
            int totalFailures,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean registeredAhead,
            ParticipantStatus status
    ) {}

    public record UnitProgressItem(
            Unit unit,
            boolean finished,
            LocalDateTime finishDate
    ) {}

    public record TestSitting(
            TestRegistration registration,
            TestResult result
    ) {}

    public record StudentDetail(
            User user,
            String pace,
            ParticipantOverviewRow stats,
            List<CourseRunEnrollment> enrollments,
            List<UnitProgressItem> unitProgress,
            List<TestSitting> testHistory,
            Optional<Test> nextTest,
            ParticipantStatus overallStatus
    ) {}

    public record TestSummaryRow(

            Test test,
            int upNext,
            int secondOrLaterTry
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
            // A staff-role user never appears on any overview (Requirement 6).
            if (user.isStaff()) continue;
            String pace = cu.getPace();

            // Number of non-Demo runs the participant is enrolled in (Requirement 5 & 6);
            // reads the same regardless of which run's overview is open.
            int courseRunCount = 0;
            for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId())) {
                if (!"demo".equalsIgnoreCase(e.getCourseRun().getStatus())) courseRunCount++;
            }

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

            // Aggregate test results by test number across every non-Demo run the
            // participant is enrolled in (Requirements 2, 3 & 6).
            List<TestRegistration> registrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            Set<Long> registeredTestIds = new HashSet<>();
            Set<Long> passedTestIds = new HashSet<>();
            int totalFailures = 0;
            LocalDateTime lastAttendance = null;
            boolean registeredAhead = false;
            Map<Long, Integer> failuresByTestId = new HashMap<>();

            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                registeredTestIds.add(testId);

                if (tr.getTestDate().getScheduledAt().isAfter(now)) {
                    registeredAhead = true;
                }

                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (result != null && result.isAttended()) {
                    LocalDateTime attendanceDate = tr.getTestDate().getScheduledAt();
                    if (lastAttendance == null || attendanceDate.isAfter(lastAttendance)) {
                        lastAttendance = attendanceDate;
                    }

                    if (Boolean.TRUE.equals(result.getPassed())) {
                        passedTestIds.add(testId);
                    } else if (Boolean.FALSE.equals(result.getPassed())) {
                        totalFailures++;
                        failuresByTestId.merge(testId, 1, Integer::sum);
                    }
                }
            }

            int registered = registeredTestIds.size();
            int passed = passedTestIds.size();

            Optional<Test> nextTestOpt = findNextNotYetPassedTest(user, course);
            Integer openFailures = null;
            if (nextTestOpt.isPresent()) {
                openFailures = failuresByTestId.getOrDefault(nextTestOpt.get().getId(), 0);
            }

            Integer daysSinceLastAttended = null;
            if (lastAttendance != null) {
                daysSinceLastAttended = (int) java.time.temporal.ChronoUnit.DAYS.between(
                        lastAttendance.toLocalDate(), now.toLocalDate()
                );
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
                // For overdue calculation, we still use the "representative" registration logic if needed,
                // but based on passedTestIds it's simpler. If they didn't pass and they are registered/overdue...
                // Actually let's stick to how it was before: check for OVERDUE or FAILED status of a representative result.
                // We need the most "significant" registration for each test (preferring passing).
                boolean isPassedTest = passedTestIds.contains(test.getId());
                if (!isPassedTest) {
                    // Check if any registration for this test is overdue or failed
                    boolean isOverdueOrFailed = false;
                    for (TestRegistration tr : registrations) {
                        if (tr.getTest().getId().equals(test.getId())) {
                            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                            TestStatus status = calculateTestStatus(tr, result, testSchedule.get(test.getId()), now);
                            if (status == TestStatus.OVERDUE || status == TestStatus.FAILED) {
                                isOverdueOrFailed = true;
                                break;
                            }
                        }
                    }
                    if (isOverdueOrFailed) testsOverdue++;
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

            rows.add(new ParticipantOverviewRow(user, pace, courseRunCount, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, totalFailures, openFailures, daysSinceLastAttended, registeredAhead, overall));
        }
        return rows;
    }

    public List<TestSummaryRow> getNextTestSummary(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<TestSummaryRow> summary = new ArrayList<>();

        for (Test test : tests) {
            int upNext = 0;
            int secondOrLaterTry = 0;

            for (de.pacer.domain.CourseUser cu : participants) {
                User user = cu.getUser();
                if (user.isStaff()) continue;

                Optional<Test> nextTestOpt = findNextNotYetPassedTest(user, course);
                if (nextTestOpt.isPresent() && nextTestOpt.get().getId().equals(test.getId())) {
                    upNext++;
                    List<TestRegistration> regs = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
                    boolean hasFailed = regs.stream()
                            .filter(tr -> tr.getTest().getId().equals(test.getId()))
                            .map(tr -> testResultRepository.findByTestRegistration(tr))
                            .flatMap(java.util.Optional::stream)
                            .anyMatch(res -> res.isAttended() && Boolean.FALSE.equals(res.getPassed()));
                    if (hasFailed) {
                        secondOrLaterTry++;
                    }
                }
            }
            summary.add(new TestSummaryRow(test, upNext, secondOrLaterTry));
        }
        return summary;
    }

    public StudentDetail getStudentDetail(Course course, User user, de.pacer.domain.CourseUser cu) {
        // 1. Statistics (reuse the overview logic for this single student)
        List<ParticipantOverviewRow> statsRows = getInstructorOverview(course, List.of(cu));
        ParticipantOverviewRow stats = statsRows.isEmpty() ? null : statsRows.get(0);

        // 2. Course runs' enrollments (Requirement 4)
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId());
        enrollments.sort(Comparator.comparingInt(CourseRunEnrollment::getSequence));

        // 3. Unit progress (Requirement 5)
        List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
        Map<Long, UnitProgress> upMap = new HashMap<>();
        for (UnitProgress up : unitProgresses) upMap.put(up.getUnit().getId(), up);

        List<Unit> allUnits = unitRepository.findByCourseOrderByRunningNumber(course);
        List<UnitProgressItem> progressItems = new ArrayList<>();
        for (Unit unit : allUnits) {
            UnitProgress up = upMap.get(unit.getId());
            if (up == null || up.getStartedAt() == null) continue; // Only show started/finished

            boolean finished = up.getFinishedAt() != null;
            progressItems.add(new UnitProgressItem(unit, finished, up.getFinishedAt()));
        }

        // 4. Test history (Requirement 6)
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
        registrations.sort(Comparator.comparing(tr -> tr.getTestDate().getScheduledAt()));
        List<TestSitting> sittings = new ArrayList<>();
        for (TestRegistration tr : registrations) {
            sittings.add(new TestSitting(tr, testResultRepository.findByTestRegistration(tr).orElse(null)));
        }

        Optional<Test> nextTest = findNextNotYetPassedTest(user, course);

        return new StudentDetail(
                user,
                cu != null ? cu.getPace() : "normal",
                stats,
                enrollments,
                progressItems,
                sittings,
                nextTest,
                stats != null ? stats.status() : ParticipantStatus.GREEN
        );
    }
}
