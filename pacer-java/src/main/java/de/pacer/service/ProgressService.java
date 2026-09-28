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

    // Attendance and pass/fail are separate facts (see spec). A test is FAILED only
    // when the student attended and a failing result was recorded; a recorded absence
    // is "not taken" (never registered / overdue); registered-or-attended but ungraded
    // is "awaiting a grade" (REGISTERED) — never failed and never overdue.
    public TestStatus calculateTestStatus(TestRegistration registration, TestResult result, LocalDateTime dueDate, LocalDateTime now) {
        boolean overdue = dueDate != null && now.isAfter(dueDate);
        // Never registered, or recorded absent -> treated as "not taken" (Req 2 & 5).
        if (registration == null || (result != null && !result.isAttended())) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        // Attended with a recorded pass/fail decision (Req 1 & 4).
        if (result != null && result.isAttended()) {
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;
        }
        // Registered or attended but no pass/fail recorded yet -> awaiting a grade (Req 3).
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

    // Test summary row for the next-test summary table
    public record TestSummaryRow(
            String testTitle,
            int upNextCount,
            int secondPlusTryCount
    ) {}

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
            int testFailures,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean registeredAhead,
            ParticipantStatus status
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

            // Aggregate test results across every non-Demo run the
            // participant is enrolled in (Requirements 2, 3 & 6).
            List<TestRegistration> allRegistrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            Set<Long> registeredTestIds = new HashSet<>();
            Set<Long> passedTestIds = new HashSet<>();
            Map<Long, List<TestResult>> resultsByTestId = new LinkedHashMap<>();

            int testFailures = 0;
            LocalDate lastAttendedDate = null;
            boolean anyFutureRegistration = false;
            LocalDate nowDate = now.toLocalDate();

            for (TestRegistration tr : allRegistrations) {
                Long testId = tr.getTest().getId();
                registeredTestIds.add(testId);
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                resultsByTestId.computeIfAbsent(testId, k -> new ArrayList<>());
                if (result != null) {
                    resultsByTestId.get(testId).add(result);
                }

                // Count a failure only when attended AND explicitly marked failed.
                // A no-show counts as neither test failures nor open failures.
                if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                    testFailures++;
                }

                // Track most recent attended date for days-since-last-attended calculation
                if (result != null && result.isAttended()) {
                    LocalDate attendedDate = tr.getTestDate().getScheduledAt().toLocalDate();
                    if (lastAttendedDate == null || attendedDate.isAfter(lastAttendedDate)) {
                        lastAttendedDate = attendedDate;
                    }
                }

                // Check for any future registration (any test on a date in the future)
                if (tr.getTestDate().getScheduledAt().toLocalDate().isAfter(nowDate)) {
                    anyFutureRegistration = true;
                }
            }

                        // Passed tests: a test number counts as passed if ANY sitting was marked passed.
            for (Long testId : resultsByTestId.keySet()) {        
                for (TestResult tr : resultsByTestId.get(testId)) {
                    if (tr.isAttended() && Boolean.TRUE.equals(tr.getPassed())) {
                        passedTestIds.add(testId);
                    }
                }
            }

            int registered = registeredTestIds.size();
            int passed = passedTestIds.size();

            // Open failures: failed sittings specifically for the student's "next" test.
            // The next test is the lowest-numbered course test with no passing result.
            Test nextNotYetPassed = null;
            for (Test t : tests) {
                if (!passedTestIds.contains(t.getId())) {
                    nextNotYetPassed = t;
                    break;
                }
            }
            Integer openFailures = null;
            if (nextNotYetPassed != null) {
                int count = 0;
                if (resultsByTestId.containsKey(nextNotYetPassed.getId())) {
                    for (TestResult tr : resultsByTestId.get(nextNotYetPassed.getId())) {
                        if (tr.isAttended() && Boolean.FALSE.equals(tr.getPassed())) {
                            count++;
                        }
                    }
                }
                openFailures = count;
            }

            // Days since last attended
            Integer daysSinceLast = null;
            if (lastAttendedDate != null) {
                daysSinceLast = Math.toIntExact(java.time.temporal.ChronoUnit.DAYS.between(lastAttendedDate, nowDate));
            }

            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            // For overdue test count: we still need representative registrations.
            // Rebuild from resultsByTestId for backward compatibility with status calc.
            Map<Long, TestRegistration> repRegByTestId = new HashMap<>();
            Map<Long, TestResult> repResultByTestId = new HashMap<>();
            for (TestRegistration tr : allRegistrations) {
                Long testId = tr.getTest().getId();
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                boolean thisPassed = result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed());
                TestResult existingResult = repResultByTestId.get(testId);
                boolean existingPassed = existingResult != null && existingResult.isAttended() && Boolean.TRUE.equals(existingResult.getPassed());
                if (!repRegByTestId.containsKey(testId) || (thisPassed && !existingPassed)) {
                    repRegByTestId.put(testId, tr);
                    repResultByTestId.put(testId, result);
                }
            }
            
            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                TestRegistration reg = repRegByTestId.get(test.getId());
                TestResult result = repResultByTestId.get(test.getId());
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

            rows.add(new ParticipantOverviewRow(user, pace, courseRunCount, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, testFailures,
                    openFailures, daysSinceLast, anyFutureRegistration, overall));
        }
        return rows;
    }

    // Build the Next-Test Summary table: for each course test, count how many of this run's
    // participants have it as "up next" and how many are on their 2nd+ attempt.
    public List<TestSummaryRow> getInstructorOverviewSummary(Course course, Long courseRunId) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        CourseRun run = courseRunRepository.findById(courseRunId).orElse(null);
        if (run == null) {
            return new ArrayList<>();
        }

        // Get the actual participants of THIS run via enrollments
        List<User> runUsers = new ArrayList<>();
        for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByCourseRun(run)) {
            if (!e.getUser().isStaff()) {
                runUsers.add(e.getUser());
            }
        }
        if (runUsers.isEmpty()) {
            return new ArrayList<>();
        }

        // Precompute each participant's passed test IDs and next-not-yet-passed test.
        record ParticipantInfo(User user, Set<Long> passedTestIds, Long nextTestId) {}
        List<ParticipantInfo> infos = new ArrayList<>();

        for (User u : runUsers) {
            List<TestRegistration> allRegs = 
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(u, course.getId());
            Set<Long> passedTestIds = new HashSet<>();
            for (TestRegistration tr : allRegs) {
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                    passedTestIds.add(tr.getTest().getId());
                }
            }
            Long nextTestId = null;
            for (Test t : tests) {
                if (!passedTestIds.contains(t.getId())) {
                    nextTestId = t.getId();
                    break;
                }
            }
            infos.add(new ParticipantInfo(u, passedTestIds, nextTestId));
        }

        // For each test, count up-next and 2nd+-try among participants of this specific run.
        List<TestSummaryRow> summaryRows = new ArrayList<>();
        for (Test t : tests) {
            int upNextCount = 0;
            int secondPlusTryCount = 0;

            for (ParticipantInfo pi : infos) {
                // Up next: this test is the participant's "next" not-yet-passed test.
                if (pi.nextTestId != null && pi.nextTestId.equals(t.getId())) {
                    upNextCount++;
                }

                // 2nd+ try: count registrations in this run for this specific test.
                List<TestRegistration> allRegsForUser = 
                        testRegistrationRepository.findByUserAndCourseIdExcludingDemo(pi.user, course.getId());
                long regs = allRegsForUser.stream()
                        .filter(tr -> tr.getTest().getId().equals(t.getId())
                                && tr.getTestDate() != null
                                && tr.getTestDate().getCourseRun().getId().equals(courseRunId))
                        .count();
                if (regs >= 2) {
                    secondPlusTryCount++;
                }
            }

            summaryRows.add(new TestSummaryRow(t.getTitle(), upNextCount, secondPlusTryCount));
        }
        return summaryRows;
    }
}
