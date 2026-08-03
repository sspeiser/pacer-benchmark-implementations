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
    private final CourseUserRepository courseUserRepository;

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
                           CourseUserRepository courseUserRepository) {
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
        this.courseUserRepository = courseUserRepository;
    }

    // =========================================================================
    // Schedule building
    // =========================================================================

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

    public UnitStatus calculateUnitStatus(UnitProgress progress, LocalDateTime dueDate, LocalDateTime now) {
        boolean overdue = dueDate != null && now.isAfter(dueDate);
        if (progress == null || progress.getStartedAt() == null) {
            return overdue ? UnitStatus.OVERDUE : UnitStatus.NOT_STARTED;
        }
        if (progress.getFinishedAt() != null) return UnitStatus.COMPLETED;
        return overdue ? UnitStatus.BEHIND : UnitStatus.IN_PROGRESS;
    }

    public TestStatus calculateTestStatus(TestRegistration registration, TestResult result, LocalDateTime dueDate, LocalDateTime now) {
        boolean notTaken = (registration == null) || (result != null && !result.isAttended());

        if (notTaken) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }

        if (result == null) {
            return TestStatus.PENDING_GRADE;
        }

        if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
        if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;

        return TestStatus.PENDING_GRADE;
    }

    public Test getNextNotYetPassedTest(User user, Course course) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<TestRegistration> registrations =
                testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());

        Set<Long> passedTestIds = new HashSet<>();
        for (TestRegistration tr : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                passedTestIds.add(tr.getTest().getId());
            }
        }

        for (Test test : tests) {
            if (!passedTestIds.contains(test.getId())) {
                return test;
            }
        }
        return null;
    }

    // =========================================================================
    // Instructor overview and details
    // =========================================================================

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
            int totalTestFailures,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean registeredAhead,
            ParticipantStatus status
    ) {}

    public record RunInfo(String title, LocalDate startDate, LocalDate endDate, String status, int sequence) {}
    public record UnitProgressInfo(int unitNumber, String title, boolean finished, LocalDateTime finishedAt) {}
    public record TestSittingInfo(String testTitle, int testNumber, LocalDateTime date, Boolean attended, Double percentage, Boolean passed, String note) {}

    public record StudentDetail(
            User user,
            String pace,
            ParticipantOverviewRow stats,
            Test nextTest,
            List<RunInfo> runs,
            List<UnitProgressInfo> unitProgress,
            List<TestSittingInfo> testHistory
    ) {}

    private ParticipantOverviewRow computeParticipantRow(Course course, de.pacer.domain.CourseUser cu, int totalUnits, int totalGoals, Map<Long, Integer> goalCountByUnit, List<Unit> units, List<Test> tests, LocalDateTime now) {
        User user = cu.getUser();
        if (user.isStaff()) return null;
        String pace = cu.getPace();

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

        List<TestRegistration> registrations =
                testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
        Map<Long, Integer> failuresByTestId = new HashMap<>();
        int totalFailures = 0;
        LocalDateTime lastAttendedAt = null;
        boolean registeredAhead = false;

        for (TestRegistration tr : registrations) {
            Long testId = tr.getTest().getId();
            if (tr.getTestDate().getScheduledAt().isAfter(now)) {
                registeredAhead = true;
            }

            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (result != null && result.isAttended()) {
                if (lastAttendedAt == null || result.getRecordedAt().isAfter(lastAttendedAt)) {
                    lastAttendedAt = result.getRecordedAt();
                }
                if (Boolean.FALSE.equals(result.getPassed())) {
                    totalFailures++;
                    failuresByTestId.merge(testId, 1, Integer::sum);
                }
            }
        }

        Set<Long> passedTestIds = new HashSet<>();
        Set<Long> registeredTestIds = new HashSet<>();
        for (TestRegistration tr : registrations) {
            registeredTestIds.add(tr.getTest().getId());
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                passedTestIds.add(tr.getTest().getId());
            }
        }

        int registered = registeredTestIds.size();
        int passed = passedTestIds.size();

        Test nextTest = getNextNotYetPassedTest(user, course);
        Integer openFailures = null;
        if (nextTest != null) {
            openFailures = failuresByTestId.getOrDefault(nextTest.getId(), 0);
        }

        Integer daysSinceLastAttended = null;
        if (lastAttendedAt != null) {
            daysSinceLastAttended = (int) Duration.between(lastAttendedAt, now).toDays();
        }

        Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
        Map<Long, TestResult> resultByTestId = new HashMap<>();
        for (TestRegistration tr : registrations) {
            Long testId = tr.getTest().getId();
            if (!registrationByTestId.containsKey(testId) || passedTestIds.contains(testId)) {
                boolean isPassing = resultByTestId.get(testId) == null ||
                                       (resultByTestId.get(testId).isAttended() && Boolean.TRUE.equals(resultByTestId.get(testId).getPassed()));
                if (!isPassing || passedTestIds.contains(testId)) {
                    registrationByTestId.put(testId, tr);
                    resultByTestId.put(testId, testResultRepository.findByTestRegistration(tr).orElse(null));
                }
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
            TestRegistration reg = registrationByTestId.get(test.getId());
            TestResult result = resultByTestId.get(test.getId());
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

        return new ParticipantOverviewRow(user, pace, courseRunCount, started, completed, totalUnits,
                goalsAchieved, totalGoals, registered, passed, totalFailures, openFailures, daysSinceLastAttended, registeredAhead, overall);
    }

    public List<ParticipantOverviewRow> getInstructorOverview(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();

        int totalGoals = 0;
        Map<Long, Integer> goalCountByUnit = new HashMap<>();
        for (Unit unit : units) {
            int count = learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
            goalCountByUnit.put(unit.getId(), count);
            totalGoals += count;
        }

        List<ParticipantOverviewRow> rows = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            ParticipantOverviewRow row = computeParticipantRow(course, cu, totalUnits, totalGoals, goalCountByUnit, units, tests, now);
            if (row != null) rows.add(row);
        }
        return rows;
    }

    public StudentDetail getStudentDetail(User user, Course course) {
        de.pacer.domain.CourseUser cu = courseUserRepository.findByUserAndCourse(user, course)
                .orElseThrow(() -> new IllegalStateException("User not enrolled in course"));

        LocalDateTime now = LocalDateTime.now();
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        int totalGoals = 0;
        Map<Long, Integer> goalCountByUnit = new HashMap<>();
        for (Unit unit : units) {
            int count = learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
            goalCountByUnit.put(unit.getId(), count);
            totalGoals += count;
        }

        ParticipantOverviewRow stats = computeParticipantRow(course, cu, totalUnits, totalGoals, goalCountByUnit, units, tests, now);
        Test nextTest = getNextNotYetPassedTest(user, course);

        List<RunInfo> runs = new ArrayList<>();
        for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId())) {
            CourseRun run = e.getCourseRun();
            runs.add(new RunInfo(run.getTitle(), run.getStartDate(), run.getEndDate(), run.getStatus(), e.getSequence()));
        }
        runs.sort(Comparator.comparingInt(r -> r.sequence()));

        List<UnitProgressInfo> unitProgress = new ArrayList<>();
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        for (UnitProgress up : unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId())) {
            progressByUnitId.put(up.getUnit().getId(), up);
        }
        for (Unit unit : units) {
            UnitProgress up = progressByUnitId.get(unit.getId());
            boolean finished = up != null && up.getFinishedAt() != null;
            LocalDateTime finishDate = finished ? up.getFinishedAt() : null;
            if (finished || (up != null && up.getStartedAt() != null)) {
                unitProgress.add(new UnitProgressInfo(unit.getRunningNumber(), unit.getTitle(), finished, finishDate));
            }
        }

        List<TestSittingInfo> testHistory = new ArrayList<>();
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
        for (TestRegistration tr : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            testHistory.add(new TestSittingInfo(
                    tr.getTest().getTitle(),
                    tr.getTest().getRunningNumber(),
                    tr.getTestDate().getScheduledAt(),
                    result != null ? result.isAttended() : null,
                    result != null ? result.getPercentage() : null,
                    result != null ? result.getPassed() : null,
                    result != null ? result.getNotes() : null
            ));
        }
        testHistory.sort(Comparator.comparing(TestSittingInfo::date));

        return new StudentDetail(user, cu.getPace(), stats, nextTest, runs, unitProgress, testHistory);
    }

    public record TestSummaryRow(String testTitle, int upNext, int secondOrLaterTry) {}

    public List<TestSummaryRow> getRunTestSummary(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<TestSummaryRow> summary = new ArrayList<>();

        for (Test test : tests) {
            int upNext = 0;
            int secondOrLaterTry = 0;

            for (de.pacer.domain.CourseUser cu : participants) {
                User user = cu.getUser();
                if (user.isStaff()) continue;

                Test nextTest = getNextNotYetPassedTest(user, course);
                if (nextTest != null && nextTest.getId().equals(test.getId())) {
                    upNext++;

                    List<TestRegistration> registrations =
                            testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
                    boolean hasFailed = false;
                    for (TestRegistration tr : registrations) {
                        if (tr.getTest().getId().equals(test.getId())) {
                            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                            if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                                hasFailed = true;
                                break;
                            }
                        }
                    }
                    if (hasFailed) secondOrLaterTry++;
                }
            }
            summary.add(new TestSummaryRow(test.getTitle(), upNext, secondOrLaterTry));
        }
        return summary;
    }
}
