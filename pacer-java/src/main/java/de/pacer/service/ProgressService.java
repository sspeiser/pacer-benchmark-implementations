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

    public boolean hasPassedAnyTest(Course course, String pace, User user) {
        List<TestRegistration> registrations =
                testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
        for (TestRegistration tr : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                return true;
            }
        }
        return false;
    }

    /**
     * Returns the next not-yet-passed test for the given user in the course —
     * i.e. the lowest-numbered test for which the user has no attended+passed result.
     * Returns null if the user has passed every test (or has no tests at all).
     */
    public Test getNextNotYetPassedTest(Course course, User user) {
        List<TestRegistration> registrations =
                testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
        Set<Long> passedTestIds = new HashSet<>();
        for (TestRegistration tr : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                passedTestIds.add(tr.getTest().getId());
            }
        }
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        for (Test test : tests) {
            if (!passedTestIds.contains(test.getId())) {
                return test;
            }
        }
        return null;   // every test passed
    }

    public List<Test> findByCourseOrderByRunningNumber(Course course) {
        return testRepository.findByCourseOrderByRunningNumber(course);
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
        NOT_REGISTERED, REGISTERED, PENDING_GRADE, PASSED, FAILED, OVERDUE;

        public String cssClass() {
            return switch (this) {
                case NOT_REGISTERED -> "grey";
                case REGISTERED -> "pending";
                case PENDING_GRADE -> "pending";
                case PASSED -> "passed";
                case FAILED, OVERDUE -> "red";
            };
        }

        public String label() {
            return switch (this) {
                case NOT_REGISTERED -> "Not yet due";
                case REGISTERED -> "Registered";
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

    public TestStatus calculateTestStatus(TestRegistration registration, TestResult result, LocalDateTime dueDate, LocalDateTime now) {
        // No registration at all: not yet due until the test date passes.
        if (registration == null) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        // Student has registered for this test but never attended.
        // Attendance is authoritative: an absence means the test was not taken.
        if (result != null && !result.isAttended()) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.PENDING_GRADE;
        }
        // Student has attended the test or we have a result that implies attendance.
        if (result != null) {
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;
            // Score recorded but no pass/fail decision yet — awaiting grade.
            return TestStatus.PENDING_GRADE;
        }
        // No result recorded at all: student registered, awaiting grading.
        // Return REGISTERED to indicate the registration state (agnostic of timing per spec).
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

    /** Per-participant summary row for an instructor overview. */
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
            int testFailures,        // Requirement 1: total failed sittings across history
            int openFailures,       // Requirement 2: failed sittings of next test; -1 if no next
            int daysSinceLastAttended, // Requirement 3: whole days since last attended; -1 if never
            boolean hasRegisteredAhead, // Requirement 4: true if any registration in the future
            String nextUnit,
            String nextTest,
            ParticipantStatus status
    ) {}

    public List<ParticipantOverviewRow> getInstructorOverview(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();

        // Precompute goal counts per unit
        int totalGoalsCount = 0;
        Map<Long, Integer> goalCountByUnit = new HashMap<>();
        for (Unit unit : units) {
            int count = learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
            goalCountByUnit.put(unit.getId(), count);
            totalGoalsCount += count;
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
            int startedCount = 0, completedCount = 0;
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getStartedAt() != null) startedCount++;
                if (up.getFinishedAt() != null) completedCount++;
            }

            List<LearningGoalProgress> goalProgresses = learningGoalProgressRepository.findByUserAndCourseId(user, course.getId());
            int goalsAchieved = goalProgresses.size();

            // Aggregate test results for a participant across their WHOLE history in
            // the course — every non-Demo run they are or were enrolled in.
            List<TestRegistration> registrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
            Map<Long, TestResult> resultByTestId = new HashMap<>();
            Set<Long> registeredTestIds = new HashSet<>();
            Set<Long> passedTestIds = new HashSet<>();

            // Requirement 1: total failed sittings — every attended+failed attempt
            int totalFailures = 0;
            LocalDateTime lastAttendedAt = null;   // for "days since last attended"

            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                registeredTestIds.add(testId);
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                boolean thisPassed = result != null && Boolean.TRUE.equals(result.getPassed());
                if (thisPassed) passedTestIds.add(testId);

                // A failure requires both attendance AND a grading of fail.
                boolean attended = result != null && result.isAttended();
                if (attended && Boolean.FALSE.equals(result.getPassed())) {
                    totalFailures++;
                }
                // Track the most recent test the student attended for "days since last"
                if (attended) {
                    LocalDateTime tdAt = tr.getTestDate().getScheduledAt();
                    if (lastAttendedAt == null || tdAt.isAfter(lastAttendedAt)) {
                        lastAttendedAt = tdAt;
                    }
                }

                // Keep the representative registration/results for each test number
                // (prefers a passing result so that overdue logic uses the best known state).
                TestResult existing = resultByTestId.get(testId);
                boolean existingPassed = existing != null && Boolean.TRUE.equals(existing.getPassed());
                if (!registrationByTestId.containsKey(testId) || (thisPassed && !existingPassed)) {
                    registrationByTestId.put(testId, tr);
                    resultByTestId.put(testId, result);
                }
            }

            // Requirement: next test for this participant — lowest-numbered test with no passing result.
            Test nextNotYetPassedTest = null;
            for (Test test : tests) {
                if (!passedTestIds.contains(test.getId())) {
                    nextNotYetPassedTest = test;
                    break;
                }
            }
            String nextTestTitle = nextNotYetPassedTest != null ? nextNotYetPassedTest.getTitle() : "\u2014";

            // Requirement: open failures — count of failed sittings OF the next test.
            int openFailures = -1;   // -1 means "not applicable (participant has nothing left to pass)"
            if (nextNotYetPassedTest != null) {
                for (TestRegistration tr : registrations) {
                    TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                    if (tr.getTest().getId().equals(nextNotYetPassedTest.getId())
                            && result != null && result.isAttended()
                            && Boolean.FALSE.equals(result.getPassed())) {
                        openFailures++;
                    }
                }
            }

            // Requirement: days since last attended test (whole days). -1 = never.
            int daysSinceLastAtt = -1;
            if (lastAttendedAt != null) {
                long diff = LocalDate.now().toEpochDay() - lastAttendedAt.toLocalDate().toEpochDay();
                daysSinceLastAtt = (int) Math.abs(diff);
            }

            // Requirement: has registered ahead — any registration with a future date.
            boolean hasRegisteredAhead = false;
            LocalDateTime todayStart = LocalDate.now().atStartOfDay();
            for (TestRegistration tr : registrations) {
                if (tr.getTestDate().getScheduledAt().isAfter(todayStart)) {
                    hasRegisteredAhead = true;
                    break;
                }
            }

            // Next unit: the first (by running number) not yet completed; "\u2014" if all done.
            String nextUnit = "\u2014";
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (up == null || up.getFinishedAt() == null) {
                    nextUnit = unit.getTitle();
                    break;
                }
            }

            // -----------------------------------------------------------------------
            // Status calculation is unchanged from before.
            // -----------------------------------------------------------------------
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

            int registered = registeredTestIds.size();
            int passed = passedTestIds.size();

            rows.add(new ParticipantOverviewRow(user, pace, courseRunCount, startedCount, completedCount, totalUnits,
                    goalsAchieved, totalGoalsCount, registered, passed, totalFailures, openFailures, daysSinceLastAtt, hasRegisteredAhead, nextUnit, nextTestTitle, overall));
        }

        return rows;
    }

    /** Run-wide summary of how each test figures as the next test for this run's participants. */
    public record NextTestSummaryRow(Test test, int upNext, int secondPlusTry) {}

    /** Build the run-wide next-test distribution for a set of participants. */
    public List<NextTestSummaryRow> buildNextTestSummary(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Map<Long, Integer> upNextByTestId = new LinkedHashMap<>();
        Map<Long, Integer> secondPlusTryById = new LinkedHashMap<>();
        for (Test t : tests) {
            upNextByTestId.put(t.getId(), 0);
            secondPlusTryById.put(t.getId(), 0);
        }

        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            if (user.isStaff()) continue;

            List<TestRegistration> registrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            Set<Long> passedTestIds = new HashSet<>();
            Map<Long, Integer> failedCountByTestId = new HashMap<>();   // failed sittings per test

            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                    passedTestIds.add(testId);
                }
                if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                    failedCountByTestId.merge(testId, 1, Integer::sum);
                }
            }

            // Find next test
            Test next = null;
            for (Test t : tests) {
                if (!passedTestIds.contains(t.getId())) {
                    next = t;
                    break;
                }
            }
            if (next == null) continue;  // all passed — contributes to nothing

            upNextByTestId.merge(next.getId(), 1, Integer::sum);
            int fails = failedCountByTestId.getOrDefault(next.getId(), 0);
            if (fails >= 1) {
                secondPlusTryById.merge(next.getId(), 1, Integer::sum);
            }
        }

        List<NextTestSummaryRow> summary = new ArrayList<>();
        for (Test t : tests) {
            summary.add(new NextTestSummaryRow(t, upNextByTestId.get(t.getId()), secondPlusTryById.get(t.getId())));
        }
        return summary;
    }
}
