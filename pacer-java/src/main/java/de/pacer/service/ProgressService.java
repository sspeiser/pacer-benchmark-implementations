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
        NOT_REGISTERED, REGISTERED, PENDING_GRADE, PASSED, FAILED, OVERDUE;

        public String cssClass() {
            return switch (this) {
                case NOT_REGISTERED, REGISTERED, PENDING_GRADE -> "grey";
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
        boolean overdue = dueDate != null && now.isAfter(dueDate);
        
        if (registration == null) {
            // Never registered: Not yet due or Overdue based on date
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        
        if (result != null) {
            // Attendance is authoritative (Requirement 2):
            // If absent, treat as a test not taken — regardless of any pass/fail value stored
            if (!result.isAttended()) {
                return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
            }
            
            // Student attended — check for pass/fail result
            // Requirement 3: no pass/fail recorded means "awaiting a grade", never overdue
            if (result.getPassed() == null) {
                return TestStatus.PENDING_GRADE;
            }
            
            // Requirement 1 & 4: attended + graded
            if (Boolean.TRUE.equals(result.getPassed())) {
                return TestStatus.PASSED;
            }
            if (Boolean.FALSE.equals(result.getPassed())) {
                return TestStatus.FAILED;
            }
        }
        
        // Registered but no result recorded at all — show as Registered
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
            int testFailures,
            Integer nextTestRunningNumber,
            int openFailures,
            String daysSinceLastAttended,
            boolean registeredAhead,
            ParticipantStatus status,
            int courseRunsCount
    ) {}

    /** Summary row for the run-level next-test distribution. */
    public record NextTestSummaryRow(
            int testRunningNumber,
            String testTitle,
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

        // Build map of running number -> test ID for next-test lookup
        Map<Integer, Test> testByRunningNumber = new HashMap<>();
        for (Test test : tests) {
            testByRunningNumber.put(test.getRunningNumber(), test);
        }

        List<ParticipantOverviewRow> rows = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            String pace = cu.getPace();
            
            // Skip staff-role users (Requirement 6)
            if (user.isStaff()) continue;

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

            // Cross-run test result aggregation (Requirement 2):
            // Aggregate by test running number across ALL runs the user has ever been enrolled in.
            Set<Integer> passedTestNumbers = testResultRepository.findPassedTestNumbersByUser(user, course.getId());
            long registered = testRegistrationRepository.countDistinctRegisteredTestsForUser(user, course.getId());
            int passed = passedTestNumbers.size();

            // Total test failures: count each attended+failed sitting across all tests and runs
            int totalFailures = (int) testResultRepository.countFailedSittingsByUser(user, course.getId());

            // Next test: the first (by running number) not yet passed; null if all passed.
            Integer nextTestRunningNumber = null;
            for (Test test : tests) {
                if (!passedTestNumbers.contains(test.getRunningNumber())) {
                    nextTestRunningNumber = test.getRunningNumber();
                    break;
                }
            }

            // Open failures: failed sittings of the next test (if there is one)
            int openFailures;
            if (nextTestRunningNumber != null) {
                openFailures = (int) testResultRepository.countFailedSittingsByUserAndTestRunningNumber(
                        user, course.getId(), nextTestRunningNumber);
            } else {
                // No next test means passed everything; open failures is effectively 0
                // but we use -1 as a placeholder to mark "not applicable" in the template
                openFailures = 0;
            }

            // Days since last attended test (or non-numeric placeholder if never attended)
            String daysSinceLastAttended;
            String maxAttendedDateStr = testResultRepository.findMaxAttendedTestDateByUser(user.getId(), course.getId());
            if (maxAttendedDateStr != null) {
                OffsetDateTime lastAttended = OffsetDateTime.parse(maxAttendedDateStr);
                long daysDiff = ChronoUnit.DAYS.between(lastAttended.toLocalDate(), now.toLocalDate());
                daysSinceLastAttended = String.valueOf(daysDiff);
            } else {
                daysSinceLastAttended = "—";
            }

            // Registered ahead: does the user have any registration for a future test date?
            boolean registeredAhead = testRegistrationRepository.hasFutureRegistration(user.getId(), course.getId());

            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            // For test overdue calculation, use cross-run aggregated results
            Set<Integer> failedTestNumbers = testResultRepository.findFailedTestNumbersByUser(user, course.getId());
            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                boolean isPassed = passedTestNumbers.contains(test.getRunningNumber());
                boolean isFailed = failedTestNumbers.contains(test.getRunningNumber());
                LocalDateTime due = testSchedule.get(test.getId());
                if (!isPassed && !isFailed && due != null && now.isAfter(due)) {
                    testsOverdue++;
                } else if (isFailed) {
                    testsOverdue++;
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

            // Count of runs this participant is enrolled in (Requirement 5)
            long courseRunsCount = courseRunEnrollmentRepository.countRunsByUserAndCourseId(user, course.getId());

            rows.add(new ParticipantOverviewRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, (int) registered, passed, totalFailures,
                    nextTestRunningNumber, openFailures, daysSinceLastAttended, registeredAhead,
                    overall, (int) courseRunsCount));
        }
        return rows;
    }

    /**
     * Computes the next-test summary for this run's participants.
     * For each test of the course, returns how many participants have that test up next,
     * and how many of those are on a second-or-later try (have at least one failed sitting).
     */
    public List<NextTestSummaryRow> getNextTestSummary(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        
        Map<Integer, Integer> upNextCountByTestNumber = new HashMap<>();
        Map<Integer, Integer> secondOrLaterTryCountByTestNumber = new HashMap<>();
        
        // Initialize counts to 0 for all tests
        for (Test test : tests) {
            upNextCountByTestNumber.put(test.getRunningNumber(), 0);
            secondOrLaterTryCountByTestNumber.put(test.getRunningNumber(), 0);
        }
        
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            if (user.isStaff()) continue;
            
            Set<Integer> passedTestNumbers = testResultRepository.findPassedTestNumbersByUser(user, course.getId());
            
            // Find next test for this participant
            Integer nextTestNumber = null;
            for (Test test : tests) {
                if (!passedTestNumbers.contains(test.getRunningNumber())) {
                    nextTestNumber = test.getRunningNumber();
                    break;
                }
            }
            
            // Only count participants who have a next test (haven't passed all)
            if (nextTestNumber != null) {
                upNextCountByTestNumber.merge(nextTestNumber, 1, Integer::sum);
                
                // Check if this participant has any failed sittings of their next test
                long failedSittings = testResultRepository.countFailedSittingsByUserAndTestRunningNumber(
                        user, course.getId(), nextTestNumber);
                if (failedSittings > 0) {
                    secondOrLaterTryCountByTestNumber.merge(nextTestNumber, 1, Integer::sum);
                }
            }
        }
        
        List<NextTestSummaryRow> summaryRows = new ArrayList<>();
        for (Test test : tests) {
            int upNext = upNextCountByTestNumber.getOrDefault(test.getRunningNumber(), 0);
            int secondOrLater = secondOrLaterTryCountByTestNumber.getOrDefault(test.getRunningNumber(), 0);
            summaryRows.add(new NextTestSummaryRow(
                    test.getRunningNumber(),
                    test.getTitle(),
                    upNext,
                    secondOrLater));
        }
        return summaryRows;
    }
}
