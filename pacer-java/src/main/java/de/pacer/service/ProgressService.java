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
        NOT_YET_DUE, PENDING_GRADE, PASSED, FAILED, OVERDUE;

        public String cssClass() {
            return switch (this) {
                case NOT_YET_DUE -> "grey";
                case PENDING_GRADE -> "pending";
                case PASSED -> "passed";
                case FAILED, OVERDUE -> "red";
            };
        }

        public String label() {
            return switch (this) {
                case NOT_YET_DUE -> "Not yet due";
                case PENDING_GRADE -> "Registered";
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
     * Calculates test status according to reporting rules:
     * - No registration: Overdue if past due date, else Not yet due.
     * - Has result and attended = true: Passed (if passed=true), Failed (if passed=false),
     *   or Pending grade (if no pass/fail recorded) — regardless of due date.
     * - Absent (attended=false) or result exists but attendance not affirmative:
     *   Overdue if past due date, else Not yet due. Never Failed.
     * - Has registration but no result at all: Pending grade (awaiting a grade),
     *   regardless of due date — per requirement 3.
     */
    public TestStatus calculateTestStatus(TestRegistration registration, TestResult result, LocalDateTime dueDate, LocalDateTime now) {
        if (registration == null) {
            // No registration ever → NOT_YET_DUE before due date, OVERDUE after
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_YET_DUE;
        }

        if (result == null) {
            // Has registration but no test result recorded → pending grade regardless of due date
            return TestStatus.PENDING_GRADE;
        }

        if (result.isAttended()) {
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;
            // Attended but no pass/fail recorded → pending grade regardless of due date
            return TestStatus.PENDING_GRADE;
        }

        // Not attended (attended=false) or no affirmative attendance: test not taken.
        // Requirement 2: absence is never a failure; it can become overdue, never failed.
        boolean overdue = dueDate != null && now.isAfter(dueDate);
        return overdue ? TestStatus.OVERDUE : TestStatus.NOT_YET_DUE;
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
            int testsFailed,
            String nextUnit,
            String nextTest,
            ParticipantStatus status,
            int totalTestFailures,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean registeredAhead,
            String nextTestTitle
    ) {}

    /** Summary row for the next-test distribution of a single course test. */
    public record NextTestSummaryRow(
            int testNumber,
            String testTitle,
            int upNextCount,
            int secondOrLaterTryCount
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
            // participant is enrolled in (Requirements 2, 3 & 6). A test number counts
            // as passed if any run's result for it is a pass; as failed if a run failed
            // it and none passed. A representative registration/result per test number
            // (preferring a passing one) drives the next-test and overdue logic.
            List<TestRegistration> registrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
            Map<Long, TestResult> resultByTestId = new HashMap<>();
            Set<Long> registeredTestIds = new HashSet<>();
            Set<Long> passedTestIds = new HashSet<>();
            
            // Track all registrations for the various per-student metrics
            int totalTestFailures = 0;          // every attended-and-failed sitting
            LocalDateTime lastAttendedDate = null;  // most recent scheduledAt where attended=true
            boolean registeredAhead = false;   // any registration with future scheduledAt
            
            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                registeredTestIds.add(testId);
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                boolean thisPassed = result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed());
                if (thisPassed) passedTestIds.add(testId);
                
                // Count every attended-and-failed sitting
                if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                    totalTestFailures++;
                }
                
                // Track most recent attended test date
                if (result != null && result.isAttended()) {
                    LocalDateTime scheduled = tr.getTestDate().getScheduledAt();
                    if (lastAttendedDate == null || scheduled.isAfter(lastAttendedDate)) {
                        lastAttendedDate = scheduled;
                    }
                }
                
                // Check for future registration
                if (tr.getTestDate().getScheduledAt().isAfter(now)) {
                    registeredAhead = true;
                }

                TestResult existing = resultByTestId.get(testId);
                boolean existingPassed = existing != null && Boolean.TRUE.equals(existing.getPassed());
                if (!registrationByTestId.containsKey(testId) || (thisPassed && !existingPassed)) {
                    registrationByTestId.put(testId, tr);
                    resultByTestId.put(testId, result);
                }
            }
            
            // Tests that are currently "failed" (latest attempt is a fail and never passed)
            Set<Long> failedTestIds = new HashSet<>();
            for (Long testId : registeredTestIds) {
                if (!passedTestIds.contains(testId)) {
                    TestResult result = resultByTestId.get(testId);
                    if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                        failedTestIds.add(testId);
                    }
                }
            }
            
            int registered = registeredTestIds.size();
            int passed = passedTestIds.size();
            int failed = failedTestIds.size();

            // Next unit: the first (by running number) not yet completed; "—" if all done.
            String nextUnit = "—";
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (up == null || up.getFinishedAt() == null) {
                    nextUnit = unit.getTitle();
                    break;
                }
            }

            // Next test: the first (by running number) not yet passed; "—" if all passed.
            String nextTest = "—";
            Test nextTestData = null;
            for (Test test : tests) {
                if (!passedTestIds.contains(test.getId())) {
                    nextTest = test.getTitle();
                    nextTestData = test;
                    break;
                }
            }

            // Open failures: count of failed sittings for the next test only.
            // null (placeholder) when student has no next test (passed everything).
            Integer openFailures = null;
            if (nextTestData != null) {
                int failuresForNextTest = 0;
                Long nextTestId = nextTestData.getId();
                for (TestRegistration tr : registrations) {
                    if (tr.getTest().getId().equals(nextTestId)) {
                        TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                        if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                            failuresForNextTest++;
                        }
                    }
                }
                openFailures = failuresForNextTest;
            }

            // Days since last attended test
            Integer daysSinceLastAttended = null;
            if (lastAttendedDate != null) {
                daysSinceLastAttended = (int) ChronoUnit.DAYS.between(lastAttendedDate.toLocalDate(), now.toLocalDate());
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

            rows.add(new ParticipantOverviewRow(user, pace, courseRunCount, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, failed, nextUnit, nextTest, overall,
                    totalTestFailures, openFailures, daysSinceLastAttended, registeredAhead, nextTestData != null ? nextTest : null));
        }
        return rows;
    }

    /**
     * Computes the next-test summary for a course run. For each test in the course,
     * returns how many participants have it as their "next test" and how many of those
     * have at least one failed sitting of that test (2nd+ try).
     */
    public List<NextTestSummaryRow> getCourseRunNextTestSummary(
            Course course, Long runId, Collection<User> participants) {

        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        LocalDateTime now = LocalDateTime.now();
        
        // For each participant, determine their next test and whether they have failed it
        Map<Long, int[]> summaryByTestId = new HashMap<>(); // testId -> [upNextCount, secondOrLaterTryCount]
        for (Test t : tests) {
            summaryByTestId.put(t.getId(), new int[]{0, 0});
        }

        for (User user : participants) {
            // Determine next test: lowest-numbered test not yet passed
            Set<Long> passedTestIds = new HashSet<>();
            List<TestRegistration> registrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            
            for (TestRegistration tr : registrations) {
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                    passedTestIds.add(tr.getTest().getId());
                }
            }

            // Find next test
            Test nextTest = null;
            for (Test t : tests) {
                if (!passedTestIds.contains(t.getId())) {
                    nextTest = t;
                    break;
                }
            }

            if (nextTest == null) continue; // passed everything, not up next on any test

            // Increment up-next count for this test
            int[] counts = summaryByTestId.get(nextTest.getId());
            counts[0]++;

            // Check if they have at least one failed sitting of this test
            boolean hasFailedSitting = false;
            Long nextTestId = nextTest.getId();
            for (TestRegistration tr : registrations) {
                if (tr.getTest().getId().equals(nextTestId)) {
                    TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                    if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                        hasFailedSitting = true;
                        break;
                    }
                }
            }
            if (hasFailedSitting) {
                counts[1]++;
            }
        }

        // Build summary rows in test order
        List<NextTestSummaryRow> rows = new ArrayList<>();
        for (Test t : tests) {
            int[] counts = summaryByTestId.get(t.getId());
            rows.add(new NextTestSummaryRow(t.getRunningNumber(), t.getTitle(), counts[0], counts[1]));
        }

        return rows;
    }
}
