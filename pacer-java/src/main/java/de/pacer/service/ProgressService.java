package de.pacer.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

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
        if (registration == null) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        // Registration exists — check result
        if (result != null) {
            // Attendance is authoritative (requirement 2)
            if (!result.isAttended()) {
                // Absent = not taken. Check overdue.
                boolean overdue = dueDate != null && now.isAfter(dueDate);
                return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
            }
            // Attended — check pass/fail
            if (Boolean.TRUE.equals(result.getPassed())) {
                return TestStatus.PASSED;
            }
            if (Boolean.FALSE.equals(result.getPassed())) {
                return TestStatus.FAILED;
            }
            // Attended but no pass/fail recorded — awaiting grade (requirement 3)
            return TestStatus.PENDING_GRADE;
        }
        // Registered, no result yet — never overdue per requirement 3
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
            int testsFailed,
            String nextUnit,
            String nextTest,
            ParticipantStatus status,
            int courseRunsCount
    ) {}

    /** Row for the per-run participant overview with richer metrics. */
    public record RunParticipantRow(
            User user,
            String pace,
            int unitsCompleted,
            int totalUnits,
            int testsRegistered,
            int testsPassed,
            int totalTestFailures,
            Integer openFailures,        // null when participant has no next test (passed everything)
            Integer daysSinceLastAttended, // null when never attended a test
            boolean hasFutureRegistration,
            ParticipantStatus status,
            int courseRunsCount,
            Integer nextTestRunningNumber // the running number of their next test; null if passed all
    ) {}

    /** Summary row: for each course test, how many participants have it up next and how many are retrying. */
    public record NextTestSummaryRow(
            int testNumber,
            String testTitle,
            int upNext,
            int secondOrLaterTry
    ) {}

    /** Holder for the run overview data: participant rows plus next-test summary. */
    public record CourseRunOverviewData(
            List<RunParticipantRow> rows,
            List<NextTestSummaryRow> summaryRows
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

        // Build a lookup of runningNumber -> Test for next-test computation
        Map<Integer, Test> testByRunningNumber = new HashMap<>();
        for (Test t : tests) {
            testByRunningNumber.put(t.getRunningNumber(), t);
        }

        List<ParticipantOverviewRow> rows = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();

            // Exclude staff users from all overviews
            if (user.isStaff()) continue;

            String pace = cu.getPace();

            // Unit progress (already cross-run — stored per user per unit, not per run)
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

            // Cross-run test aggregation: group registrations by test running_number,
            // excluding Demo-run registrations (Requirement 6).
            List<TestRegistration> allRegistrations =
                    testRegistrationRepository.findWithTestDateAndCourseRunByUserAndCourseId(user, course.getId());

            // Track which running_numbers have any non-Demo registration
            Set<Integer> registeredRunningNumbers = new HashSet<>();
            // Track pass per running_number (pass wins over anything)
            Map<Integer, Boolean> passedByRunningNumber = new HashMap<>();
            // Track attended-and-fail per running_number — for failed count (requirement 1)
            Map<Integer, Boolean> attendedAndFailedByRunningNumber = new HashMap<>();

            for (TestRegistration tr : allRegistrations) {
                // Exclude Demo-run registrations
                String runStatus = tr.getTestDate().getCourseRun().getStatus();
                if ("demo".equalsIgnoreCase(runStatus)) continue;

                int rn = tr.getTest().getRunningNumber();
                registeredRunningNumbers.add(rn);

                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent()) {
                    TestResult r = result.get();
                    if (Boolean.TRUE.equals(r.getPassed())) {
                        passedByRunningNumber.put(rn, true);  // pass wins over anything
                    } else if (!passedByRunningNumber.containsKey(rn) && r.isAttended()
                            && Boolean.FALSE.equals(r.getPassed())) {
                        // Only count as failed when attended AND graded as fail (requirement 1)
                        attendedAndFailedByRunningNumber.put(rn, true);
                    }
                }
            }

            int registered = registeredRunningNumbers.size();
            int passed = (int) passedByRunningNumber.values().stream().filter(v -> v).count();
            // Failed count: attended-and-fail tests that do not have a pass for the same running_number
            int failed = (int) attendedAndFailedByRunningNumber.keySet().stream()
                    .filter(rn -> !Boolean.TRUE.equals(passedByRunningNumber.get(rn)))
                    .count();

            // Next unit: the first (by running number) not yet completed; "—" if all done.
            String nextUnit = "—";
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (up == null || up.getFinishedAt() == null) {
                    nextUnit = unit.getTitle();
                    break;
                }
            }

            // Next test: the first running_number not yet passed; "—" if all passed.
            String nextTest = "—";
            for (Test test : tests) {
                if (!passedByRunningNumber.containsKey(test.getRunningNumber())
                        || !Boolean.TRUE.equals(passedByRunningNumber.get(test.getRunningNumber()))) {
                    nextTest = test.getTitle();
                    break;
                }
            }

            // Course runs count: non-Demo enrollments for this user on this course
            List<CourseRunEnrollment> userEnrollments =
                    courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId());
            int courseRunsCount = 0;
            for (CourseRunEnrollment e : userEnrollments) {
                if (!"demo".equalsIgnoreCase(e.getCourseRun().getStatus())) {
                    courseRunsCount++;
                }
            }

            // Overdue computation uses schedule derived from enrollments and pace
            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                boolean hasPassForThisTest = Boolean.TRUE.equals(passedByRunningNumber.getOrDefault(test.getRunningNumber(), false));
                boolean hasAttendedFail = attendedAndFailedByRunningNumber.containsKey(test.getRunningNumber())
                        && !Boolean.TRUE.equals(passedByRunningNumber.get(test.getRunningNumber()));
                boolean isRegistered = registeredRunningNumbers.contains(test.getRunningNumber());

                TestStatus testStatus;
                if (hasPassForThisTest) {
                    testStatus = TestStatus.PASSED;
                } else if (hasAttendedFail) {
                    testStatus = TestStatus.FAILED;
                } else if (isRegistered) {
                    // Registered but no attended+fail result — awaiting grade, never overdue (requirement 3)
                    testStatus = TestStatus.PENDING_GRADE;
                } else {
                    // Not registered at all
                    boolean overdue = testSchedule.containsKey(test.getId())
                            && now.isAfter(testSchedule.get(test.getId()));
                    testStatus = overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
                }

                if (testStatus == TestStatus.OVERDUE || testStatus == TestStatus.FAILED) testsOverdue++;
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
                    goalsAchieved, totalGoals, registered, passed, failed, nextUnit, nextTest, overall,
                    courseRunsCount));
        }
        return rows;
    }

    // =========================================================================
    // Course-run overview (richer per-student metrics + next-test summary)
    // =========================================================================

    @Transactional(readOnly = true)
    public CourseRunOverviewData getCourseRunOverview(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();
        LocalDate today = LocalDate.now(BERLIN);

        // Precompute goal counts per unit
        Map<Long, Integer> goalCountByUnit = new HashMap<>();
        for (Unit unit : units) {
            goalCountByUnit.put(unit.getId(), learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size());
        }

        List<RunParticipantRow> rows = new ArrayList<>();

        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();

            // Exclude staff users
            if (user.isStaff()) continue;

            String pace = cu.getPace();

            // --- Unit progress (cross-run, stored per user per unit) ---
            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            int completed = 0;
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getFinishedAt() != null) completed++;
            }

            // --- Cross-run test aggregation ---
            List<TestRegistration> allRegistrations =
                    testRegistrationRepository.findWithTestDateAndCourseRunByUserAndCourseId(user, course.getId());

            Set<Integer> registeredRunningNumbers = new HashSet<>();
            Map<Integer, Boolean> passedByRunningNumber = new HashMap<>();

            for (TestRegistration tr : allRegistrations) {
                // Exclude Demo-run registrations
                String runStatus = tr.getTestDate().getCourseRun().getStatus();
                if ("demo".equalsIgnoreCase(runStatus)) continue;

                int rn = tr.getTest().getRunningNumber();
                registeredRunningNumbers.add(rn);

                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent() && Boolean.TRUE.equals(result.get().getPassed())) {
                    passedByRunningNumber.put(rn, true);
                }
            }

            int registered = registeredRunningNumbers.size();
            int passed = (int) passedByRunningNumber.values().stream().filter(v -> v).count();

            // --- Next test: lowest running number without a passing result ---
            Integer nextTestRunningNumber = null;
            for (Test test : tests) {
                if (!Boolean.TRUE.equals(passedByRunningNumber.getOrDefault(test.getRunningNumber(), false))) {
                    nextTestRunningNumber = test.getRunningNumber();
                    break;
                }
            }

            // --- Total test failures: count each failed sitting individually ---
            long totalTestFailures = testResultRepository.countTotalFailedSittingsByUser(user, course.getId());

            // --- Open failures: failed sittings of the next test ---
            Integer openFailures;
            if (nextTestRunningNumber != null) {
                long openFails = testResultRepository.countFailedSittingsByUserAndRunningNumber(
                        user, nextTestRunningNumber);
                openFailures = (int) openFails;
            } else {
                openFailures = null; // passed everything — no next test
            }

            // --- Days since last attended test ---
            Integer daysSinceLastAttended;
            Optional<LocalDateTime> mostRecentAttended =
                    testResultRepository.findMostRecentAttendedTestDate(user, course.getId());
            if (mostRecentAttended.isPresent()) {
                LocalDateTime attendedDate = mostRecentAttended.get();
                long days = Period.between(attendedDate.toLocalDate(), today).getDays();
                daysSinceLastAttended = (int) days;
            } else {
                daysSinceLastAttended = null;
            }

            // --- Registered ahead: any future registration? ---
            boolean hasFutureRegistration = testRegistrationRepository.hasFutureRegistration(user, now);

            // --- Course runs count ---
            List<CourseRunEnrollment> userEnrollments =
                    courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId());
            int courseRunsCount = 0;
            for (CourseRunEnrollment e : userEnrollments) {
                if (!"demo".equalsIgnoreCase(e.getCourseRun().getStatus())) {
                    courseRunsCount++;
                }
            }

            // --- Overdue status computation (same logic as instructor overview) ---
            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            // Build attended-and-fail lookup for overdue test computation
            Map<Integer, Boolean> attendedAndFailedByRunningNumber = new HashMap<>();
            for (TestRegistration tr : allRegistrations) {
                String runStatus = tr.getTestDate().getCourseRun().getStatus();
                if ("demo".equalsIgnoreCase(runStatus)) continue;
                int rn = tr.getTest().getRunningNumber();
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent()) {
                    TestResult r = result.get();
                    if (!passedByRunningNumber.containsKey(rn) && r.isAttended()
                            && Boolean.FALSE.equals(r.getPassed())) {
                        attendedAndFailedByRunningNumber.put(rn, true);
                    }
                }
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                boolean hasPassForThisTest = Boolean.TRUE.equals(passedByRunningNumber.getOrDefault(test.getRunningNumber(), false));
                boolean hasAttendedFail = attendedAndFailedByRunningNumber.containsKey(test.getRunningNumber())
                        && !Boolean.TRUE.equals(passedByRunningNumber.get(test.getRunningNumber()));
                boolean isRegistered = registeredRunningNumbers.contains(test.getRunningNumber());

                TestStatus testStatus;
                if (hasPassForThisTest) {
                    testStatus = TestStatus.PASSED;
                } else if (hasAttendedFail) {
                    testStatus = TestStatus.FAILED;
                } else if (isRegistered) {
                    testStatus = TestStatus.PENDING_GRADE;
                } else {
                    boolean overdue = testSchedule.containsKey(test.getId())
                            && now.isAfter(testSchedule.get(test.getId()));
                    testStatus = overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
                }

                if (testStatus == TestStatus.OVERDUE || testStatus == TestStatus.FAILED) testsOverdue++;
            }

            ParticipantStatus overall;
            if (unitsOverdue >= 4 || testsOverdue >= 2) {
                overall = ParticipantStatus.RED;
            } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
                overall = ParticipantStatus.YELLOW;
            } else {
                overall = ParticipantStatus.GREEN;
            }

            rows.add(new RunParticipantRow(user, pace, completed, totalUnits, registered, passed,
                    (int) totalTestFailures, openFailures, daysSinceLastAttended,
                    hasFutureRegistration, overall, courseRunsCount, nextTestRunningNumber));
        }

        // --- Next-test summary: for each test, how many participants have it up next ---
        // and how many of those are on a 2nd+ try (have at least one failed sitting).
        List<NextTestSummaryRow> summaryRows = new ArrayList<>();
        for (Test test : tests) {
            int rn = test.getRunningNumber();
            int upNextCount = 0;
            int retryCount = 0;
            for (RunParticipantRow row : rows) {
                if (Integer.valueOf(rn).equals(row.nextTestRunningNumber())) {
                    upNextCount++;
                    // Check if they have at least one failed sitting of this test
                    long failsOfThisTest = testResultRepository.countFailedSittingsByUserAndRunningNumber(
                            row.user(), rn);
                    if (failsOfThisTest > 0) {
                        retryCount++;
                    }
                }
            }
            summaryRows.add(new NextTestSummaryRow(rn, test.getTitle(), upNextCount, retryCount));
        }

        return new CourseRunOverviewData(rows, summaryRows);
    }
}
