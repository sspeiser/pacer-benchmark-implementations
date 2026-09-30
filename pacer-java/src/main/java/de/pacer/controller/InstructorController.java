package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import de.pacer.service.ProgressService;
import de.pacer.web.CourseContext;
import de.pacer.web.dto.CourseRunRow;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.stereotype.Controller;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.mvc.support.RedirectAttributes;

import java.io.PrintWriter;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.time.format.DateTimeFormatter;
import java.util.*;

@Controller
@RequestMapping("/courses/{slug}/instructor")
public class InstructorController {

    private final CourseRepository courseRepository;
    private final CourseUserRepository courseUserRepository;
    private final CourseAccessRequestRepository accessRequestRepository;
    private final UnitRepository unitRepository;
    private final CourseRunRepository courseRunRepository;
    private final CourseRunEnrollmentRepository courseRunEnrollmentRepository;
    private final TestDateRepository testDateRepository;
    private final TestRepository testRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
    private final UnitProgressRepository unitProgressRepository;
    private final UserRepository userRepository;
    private final ProgressService progressService;

    public InstructorController(CourseRepository courseRepository,
                                CourseUserRepository courseUserRepository,
                                CourseAccessRequestRepository accessRequestRepository,
                                UnitRepository unitRepository,
                                CourseRunRepository courseRunRepository,
                                CourseRunEnrollmentRepository courseRunEnrollmentRepository,
                                TestDateRepository testDateRepository,
                                TestRepository testRepository,
                                TestRegistrationRepository testRegistrationRepository,
                                TestResultRepository testResultRepository,
                                UnitProgressRepository unitProgressRepository,
                                UserRepository userRepository,
                                ProgressService progressService) {
        this.courseRepository = courseRepository;
        this.courseUserRepository = courseUserRepository;
        this.accessRequestRepository = accessRequestRepository;
        this.unitRepository = unitRepository;
        this.courseRunRepository = courseRunRepository;
        this.courseRunEnrollmentRepository = courseRunEnrollmentRepository;
        this.testDateRepository = testDateRepository;
        this.testRepository = testRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.testResultRepository = testResultRepository;
        this.unitProgressRepository = unitProgressRepository;
        this.userRepository = userRepository;
        this.progressService = progressService;
    }

    // =========================================================================
    // Helpers
    // =========================================================================

    private User resolveUser(UserDetails principal) {
        return userRepository.findByEmail(principal.getUsername())
                .orElseThrow(() -> new IllegalStateException("User not found"));
    }

    private Course resolveCourse(String slug) {
        return courseRepository.findBySlug(slug)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Course not found"));
    }

    private CourseContext buildContext(User user, Course course) {
        CourseUser cu = courseUserRepository.findByUserAndCourse(user, course).orElse(null);
        return CourseContext.from(course, cu, user.isStaff());
    }

    private void requireInstructor(CourseContext ctx) {
        if (!ctx.canInstruct()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Instructor access required");
        }
    }

    private static final String INSTRUCTORS_ONLY_MESSAGE = "Only instructors can change enrollments.";

    private void requireCourseAccess(CourseContext ctx) {
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
        }
    }

    private String refuseEnrollmentChange(RedirectAttributes ra, String slug, Long runId) {
        ra.addFlashAttribute("errorMessage", INSTRUCTORS_ONLY_MESSAGE);
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/enrollments";
    }

    // =========================================================================
    // Dashboard
    // =========================================================================

    @GetMapping("")
    public String dashboard(@PathVariable String slug,
                            @AuthenticationPrincipal UserDetails principal,
                            Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        long participantCount = courseUserRepository.findByCourseAndIsParticipantTrue(course).size();
        long pendingRequests = accessRequestRepository.findByCourseOrderByRequestedAt(course).size();
        List<CourseRun> runs = courseRunRepository.findByCourseOrderByStartDate(course);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("participantCount", participantCount);
        model.addAttribute("pendingRequests", pendingRequests);
        model.addAttribute("runs", runs);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("currentUser", user);
        return "courses/instructor_dashboard";
    }

    // =========================================================================
    // Participant overview
    // =========================================================================

    @GetMapping("/overview")
    public String participantOverview(@PathVariable String slug,
                                      @RequestParam(required = false) String format,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model,
                                      HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);
        List<ProgressService.ParticipantOverviewRow> rows = progressService.getInstructorOverview(course, participants);

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed,Failed");
            for (ProgressService.ParticipantOverviewRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%d%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed(), row.failedTests());
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("rows", rows);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("currentUser", user);
        return "courses/participant_overview";
    }

    // =========================================================================
    // Access requests
    // =========================================================================

    @GetMapping("/requests")
    public String listRequests(@PathVariable String slug,
                               @AuthenticationPrincipal UserDetails principal,
                               Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseAccessRequest> requests = accessRequestRepository.findByCourseOrderByRequestedAt(course);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("requests", requests);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("currentUser", user);
        return "courses/manage_access_requests";
    }

    @PostMapping("/requests/{id}/approve")
    public String approveRequest(@PathVariable String slug,
                                 @PathVariable Long id,
                                 @RequestParam(defaultValue = "normal") String pace,
                                 @AuthenticationPrincipal UserDetails principal,
                                 RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseAccessRequest req = accessRequestRepository.findWithUserAndCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Create or update CourseUser
        CourseUser cu = courseUserRepository.findByUserAndCourse(req.getUser(), course)
                .orElse(new CourseUser());
        cu.setUser(req.getUser());
        cu.setCourse(course);
        cu.setParticipant(true);
        cu.setPace(pace);
        courseUserRepository.save(cu);

        accessRequestRepository.delete(req);
        redirectAttributes.addFlashAttribute("successMessage",
                "Approved: " + req.getUser().getDisplayName());
        return "redirect:/courses/" + slug + "/instructor/requests";
    }

    @PostMapping("/requests/{id}/reject")
    public String rejectRequest(@PathVariable String slug,
                                @PathVariable Long id,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseAccessRequest req = accessRequestRepository.findWithUserAndCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        accessRequestRepository.delete(req);
        redirectAttributes.addFlashAttribute("successMessage", "Request rejected.");
        return "redirect:/courses/" + slug + "/instructor/requests";
    }

    // =========================================================================
    // Participants management
    // =========================================================================

    @GetMapping("/participants")
    public String listParticipants(@PathVariable String slug,
                                   @AuthenticationPrincipal UserDetails principal,
                                   Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("participants", participants);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("currentUser", user);
        return "courses/manage_participants";
    }

    @PostMapping("/participants/{id}/remove")
    public String removeParticipant(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseUser cu = courseUserRepository.findById(id)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (cu.isInstructor()) {
            cu.setParticipant(false);
            courseUserRepository.save(cu);
        } else {
            courseUserRepository.delete(cu);
        }
        redirectAttributes.addFlashAttribute("successMessage", "Participant removed.");
        return "redirect:/courses/" + slug + "/instructor/participants";
    }

    @PostMapping("/participants/{id}/change-pace")
    public String changeParticipantPace(@PathVariable String slug,
                                        @PathVariable Long id,
                                        @RequestParam String pace,
                                        @AuthenticationPrincipal UserDetails principal,
                                        RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseUser cu = courseUserRepository.findById(id)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        cu.setPace(pace);
        courseUserRepository.save(cu);
        redirectAttributes.addFlashAttribute("successMessage", "Pace updated.");
        return "redirect:/courses/" + slug + "/instructor/participants";
    }

    // =========================================================================
    // Participant detail (read-only)
    // =========================================================================

    public record UnitProgressRow(Unit unit, boolean finished, LocalDateTime finishedAt) {}

    public record TestSittingRow(Test test,
                                 LocalDateTime testDate,
                                 boolean recorded,
                                 boolean attended,
                                 Double percentage,
                                 Boolean passed,
                                 String note) {}

    @GetMapping("/participants/{userId}")
    @Transactional(readOnly = true)
    public String participantDetail(@PathVariable String slug,
                                    @PathVariable Long userId,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        User participant = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Participant not found"));
        CourseUser cu = courseUserRepository.findByUserAndCourse(participant, course)
                .filter(CourseUser::isParticipant)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Participant not found"));

        // Same headline figures as the run overview for this course.
        List<ProgressService.ParticipantOverviewRow> overview =
                progressService.getInstructorOverview(course, List.of(cu));
        if (overview.isEmpty()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Participant not found");
        }
        ProgressService.ParticipantOverviewRow row = overview.get(0);

        // Course runs the participant is enrolled in, in enrollment order.
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository
                .findByUserAndCourseId(participant, course.getId()).stream()
                .filter(e -> !"demo".equalsIgnoreCase(e.getCourseRun().getStatus()))
                .sorted(Comparator.comparingInt(CourseRunEnrollment::getSequence))
                .toList();

        // Finished and in-progress units, in running order.
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        for (UnitProgress up : unitProgressRepository.findByUserAndCourseIdFetchUnit(participant, course.getId())) {
            progressByUnitId.put(up.getUnit().getId(), up);
        }
        List<UnitProgressRow> unitRows = new ArrayList<>();
        for (Unit unit : unitRepository.findByCourseOrderByRunningNumber(course)) {
            UnitProgress up = progressByUnitId.get(unit.getId());
            if (up == null) continue;
            if (up.getFinishedAt() != null) {
                unitRows.add(new UnitProgressRow(unit, true, up.getFinishedAt()));
            } else if (up.getStartedAt() != null) {
                unitRows.add(new UnitProgressRow(unit, false, null));
            }
        }

        // Test sittings: one row per registration, in test date order.
        List<TestRegistration> registrations = testRegistrationRepository
                .findByUserAndCourseId(participant, course.getId()).stream()
                .filter(r -> !"demo".equalsIgnoreCase(r.getTestDate().getCourseRun().getStatus()))
                .sorted(Comparator
                        .comparing((TestRegistration r) -> r.getTestDate().getScheduledAt(),
                                Comparator.nullsLast(Comparator.naturalOrder()))
                        .thenComparingInt(r -> r.getTest().getRunningNumber()))
                .toList();
        List<TestSittingRow> sittings = new ArrayList<>();
        for (TestRegistration reg : registrations) {
            Optional<TestResult> result = testResultRepository.findByTestRegistration(reg);
            if (result.isEmpty()) {
                sittings.add(new TestSittingRow(reg.getTest(), reg.getTestDate().getScheduledAt(),
                        false, false, null, null, null));
                continue;
            }
            TestResult r = result.get();
            // A no-show is not a pass or a fail: only attended results state an outcome.
            Boolean passed = r.isAttended() && r.getPassed() != null ? r.getPassed() : null;
            sittings.add(new TestSittingRow(reg.getTest(), reg.getTestDate().getScheduledAt(),
                    true, r.isAttended(), r.getPercentage(), passed, r.getNotes()));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("participant", participant);
        model.addAttribute("row", row);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("unitProgress", unitRows);
        model.addAttribute("sittings", sittings);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("currentUser", user);
        return "courses/participant_detail";
    }

    // =========================================================================
    // Course runs
    // =========================================================================

    private static final java.util.regex.Pattern SEMESTER_PATTERN =
            java.util.regex.Pattern.compile("^\\d{4}-(SS|WS)$");
    private static final List<String> STUDY_PROGRAMS = List.of("BIF", "BWI");
    private static final List<String> COURSE_LEVELS = List.of("PRO-1", "PRO-2");
    private static final List<String> STATUSES = List.of("active", "completed", "demo");

    private List<CourseRun> myActiveRuns(Course course, User user) {
        return courseRunRepository.findByCourseAndInstructorAndStatus(course, user, "active");
    }

    private List<User> instructorCandidates(Course course, CourseRun run) {
        java.util.LinkedHashMap<Long, User> byId = new java.util.LinkedHashMap<>();
        for (User u : userRepository.findByIsStaffTrue()) {
            byId.put(u.getId(), u);
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            byId.put(cu.getUser().getId(), cu.getUser());
        }
        // The run's currently assigned instructor is always among the options.
        if (run != null && run.getInstructor() != null) {
            byId.put(run.getInstructor().getId(), run.getInstructor());
        }
        List<User> candidates = new ArrayList<>(byId.values());
        candidates.sort(Comparator.comparing(User::getUsername,
                Comparator.nullsLast(Comparator.naturalOrder())));
        return candidates;
    }

    private void addFormModel(Model model, String slug, Course course, ContextUserHolder userHolder,
                              CourseRun run) {
        model.addAttribute("ctx", userHolder.ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructorCandidates", instructorCandidates(course, run));
        model.addAttribute("studyPrograms", STUDY_PROGRAMS);
        model.addAttribute("courseLevels", COURSE_LEVELS);
        model.addAttribute("statuses", STATUSES);
        model.addAttribute("currentUser", userHolder.user);
    }

    private record ContextUserHolder(CourseContext ctx, User user) {}

    @GetMapping({"/courseruns", "/courseruns/"})
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(name = "status", required = false, defaultValue = "all") String statusFilter,
                                 @RequestParam(name = "scope", required = false, defaultValue = "all") String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs = new ArrayList<>(courseRunRepository.findByCourseWithInstructor(course));

        // Status filter (default: all statuses)
        String wantedStatus = statusFilter == null ? "all" : statusFilter.trim().toLowerCase();
        if (!"all".equals(wantedStatus) && !wantedStatus.isBlank()) {
            runs = runs.stream()
                    .filter(r -> wantedStatus.equals(r.getStatus()))
                    .collect(java.util.stream.Collectors.toList());
        }

        // Scope filter (default: all runs)
        if ("my".equalsIgnoreCase(scope) && scope != null) {
            runs = runs.stream()
                    .filter(r -> r.getInstructor() != null && user.getId().equals(r.getInstructor().getId()))
                    .collect(java.util.stream.Collectors.toList());
        }

        // Sort: semester descending (unset semester sorts last),
        // then study program ascending, then course level ascending.
        runs.sort(Comparator
                .<CourseRun, Boolean>comparing(r -> r.getSemester() == null)
                .thenComparing(CourseRun::getSemester, Comparator.nullsLast(Comparator.reverseOrder()))
                .thenComparing(CourseRun::getStudyProgram, Comparator.nullsLast(Comparator.naturalOrder()))
                .thenComparing(CourseRun::getCourseLevel, Comparator.nullsLast(Comparator.naturalOrder())));

        List<CourseRunRow> rows = new ArrayList<>();
        for (CourseRun run : runs) {
            long testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run).size();
            // The Enrolled count excludes staff-role users, and Demo-run enrollments
            // contribute to no count.
            long enrolled = "demo".equalsIgnoreCase(run.getStatus()) ? 0L
                    : courseRunEnrollmentRepository.findByCourseRun(run).stream()
                            .filter(e -> !e.getUser().isStaff()).count();
            rows.add(new CourseRunRow(run, testDates, enrolled));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("rows", rows);
        model.addAttribute("currentStatus", statusFilter == null || statusFilter.isBlank() ? "all" : statusFilter.trim().toLowerCase());
        model.addAttribute("currentScope", scope == null || scope.isBlank() ? "all" : scope.trim().toLowerCase());
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    @GetMapping({"/courseruns/new", "/courseruns/new/"})
    public String newCourseRunForm(@PathVariable String slug,
                                   @AuthenticationPrincipal UserDetails principal,
                                   Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireCourseAccess(ctx);
        if (!ctx.canInstruct()) {
            model.addAttribute("errorMessage", INSTRUCTORS_ONLY_MESSAGE);
        }

        addFormModel(model, slug, course, new ContextUserHolder(ctx, user), null);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("formHeading", "Create course run");
        model.addAttribute("formAction", "/courses/" + course.getSlug() + "/instructor/courseruns/new");
        Map<String, String> values = new HashMap<>();
        values.put("status", "active");
        values.put("weeks", "12");
        values.put("test_date_count", "6");
        model.addAttribute("values", values);
        return "courses/course_run_form";
    }

    @PostMapping({"/courseruns/new", "/courseruns/new/"})
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam(required = false) String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(name = "study_program", required = false) String studyProgram,
                                  @RequestParam(name = "course_level", required = false) String courseLevel,
                                  @RequestParam(name = "instructor", required = false) Long instructorId,
                                  @RequestParam(required = false) String status,
                                  @RequestParam(name = "start_date", required = false) String startDate,
                                  @RequestParam(name = "end_date", required = false) String endDate,
                                  @RequestParam(required = false) Integer weeks,
                                  @RequestParam(name = "excluded_weeks", required = false) String excludedWeeks,
                                  @RequestParam(name = "test_date_count", required = false) Integer testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireCourseAccess(ctx);
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", INSTRUCTORS_ONLY_MESSAGE);
            return "redirect:/courses/" + slug + "/instructor/courseruns/new";
        }

        String normalizedStatus = status == null || status.isBlank() ? "active" : status.trim().toLowerCase();

        String error = validateCourseRun(semester, normalizedStatus, startDate, endDate);
        if (error == null) {
            CourseRun run = new CourseRun();
            populateCourseRun(run, course, title, semester, studyProgram, courseLevel,
                    instructorId, normalizedStatus, startDate, endDate,
                    weeks, excludedWeeks, testDateCount);
            courseRunRepository.save(run);
            redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/";
        }

        addFormModel(model, slug, course, new ContextUserHolder(ctx, user), null);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("formHeading", "Create course run");
        model.addAttribute("formAction", "/courses/" + course.getSlug() + "/instructor/courseruns/new");
        model.addAttribute("values", formValues(title, semester, studyProgram, courseLevel,
                instructorId, normalizedStatus, startDate, endDate, weeks, excludedWeeks, testDateCount));
        model.addAttribute("error", error);
        return "courses/course_run_form";
    }

    @GetMapping({"/courseruns/{id}/edit", "/courseruns/{id}/edit/"})
    public String editCourseRunForm(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireCourseAccess(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (!ctx.canInstruct()) {
            model.addAttribute("errorMessage", INSTRUCTORS_ONLY_MESSAGE);
        }

        addFormModel(model, slug, course, new ContextUserHolder(ctx, user), run);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("formHeading", "Edit course run");
        model.addAttribute("formAction", "/courses/" + course.getSlug() + "/instructor/courseruns/" + run.getId() + "/edit");
        model.addAttribute("values", formValues(run.getTitle(), run.getSemester(), run.getStudyProgram(),
                run.getCourseLevel(),
                run.getInstructor() != null ? String.valueOf(run.getInstructor().getId()) : null,
                run.getStatus(), run.getStartDate().toString(), run.getEndDate().toString(),
                run.getWeeks(), weekJsonToRaw(run.getExcludedWeeks()), run.getTestDateCount()));
        return "courses/course_run_form";
    }

    @PostMapping({"/courseruns/{id}/edit", "/courseruns/{id}/edit/"})
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam(required = false) String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(name = "study_program", required = false) String studyProgram,
                                  @RequestParam(name = "course_level", required = false) String courseLevel,
                                  @RequestParam(name = "instructor", required = false) Long instructorId,
                                  @RequestParam(required = false) String status,
                                  @RequestParam(name = "start_date", required = false) String startDate,
                                  @RequestParam(name = "end_date", required = false) String endDate,
                                  @RequestParam(required = false) Integer weeks,
                                  @RequestParam(name = "excluded_weeks", required = false) String excludedWeeks,
                                  @RequestParam(name = "test_date_count", required = false) Integer testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireCourseAccess(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", INSTRUCTORS_ONLY_MESSAGE);
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit";
        }

        String normalizedStatus = status == null || status.isBlank() ? "active" : status.trim().toLowerCase();
        String error = validateCourseRun(semester, normalizedStatus, startDate, endDate);
        if (error == null) {
            populateCourseRun(run, course, title, semester, studyProgram, courseLevel, instructorId,
                    normalizedStatus, startDate, endDate, weeks, excludedWeeks, testDateCount);
            courseRunRepository.save(run);
            redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/";
        }

        addFormModel(model, slug, course, new ContextUserHolder(ctx, user), run);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("formHeading", "Edit course run");
        model.addAttribute("formAction", "/courses/" + course.getSlug() + "/instructor/courseruns/" + run.getId() + "/edit");
        model.addAttribute("values", formValues(title, semester, studyProgram, courseLevel,
                instructorId, normalizedStatus, startDate, endDate, weeks, excludedWeeks, testDateCount));
        model.addAttribute("error", error);
        return "courses/course_run_form";
    }

    // =========================================================================
    // Run test dates page
    // =========================================================================

    @GetMapping({"/courseruns/{id}/testdates", "/courseruns/{id}/testdates/"})
    public String courseRunTestDates(@PathVariable String slug,
                                     @PathVariable Long id,
                                     @AuthenticationPrincipal UserDetails principal,
                                     Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        Map<Long, Integer> registrationCounts = new HashMap<>();
        for (TestDate td : testDates) {
            registrationCounts.put(td.getId(), testRegistrationRepository.findByTestDateWithDetails(td).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("testDates", testDates);
        model.addAttribute("registrationCounts", registrationCounts);
        model.addAttribute("currentUser", user);
        return "courses/course_run_testdates";
    }

    // =========================================================================
    // Run schedule
    // =========================================================================

    @GetMapping({"/courseruns/{id}/schedule", "/courseruns/{id}/schedule/"})
    public String courseRunSchedule(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRun(run);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("units", units);
        model.addAttribute("testDates", testDates);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("currentUser", user);
        return "courses/course_run_schedule";
    }

    // =========================================================================
    // Test date creation
    // =========================================================================

    @GetMapping({"/courseruns/{id}/create-test-dates", "/courseruns/{id}/create-test-dates/"})
    public String createTestDatesForm(@PathVariable String slug,
                                      @PathVariable Long id,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("currentUser", user);
        return "courses/create_test_dates";
    }

    @PostMapping({"/courseruns/{id}/create-test-dates", "/courseruns/{id}/create-test-dates/"})
    @Transactional
    public String createTestDates(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam(name = "first_date") String firstDate,
                                  @RequestParam(name = "first_time") String firstTime,
                                  @RequestParam(name = "interval", defaultValue = "2") int intervalWeeks,
                                  @RequestParam(name = "number_of_tests", required = false) Integer numberOfTests,
                                  @RequestParam(name = "skip_dates", required = false) String skipDates,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Parse skip dates
        Set<LocalDate> skipSet = new HashSet<>();
        if (skipDates != null && !skipDates.isBlank()) {
            for (String s : skipDates.split("[,\\n]")) {
                String trimmed = s.trim();
                if (!trimmed.isEmpty()) {
                    try {
                        skipSet.add(LocalDate.parse(trimmed));
                    } catch (Exception ignored) {}
                }
            }
        }

        LocalDate date = LocalDate.parse(firstDate);
        LocalTime time = LocalTime.parse(firstTime);
        int count = (numberOfTests != null && numberOfTests > 0) ? numberOfTests : run.getTestDateCount();

        // Delete existing test dates
        testDateRepository.deleteByCourseRun(run);

        List<TestDate> created = new ArrayList<>();
        int generated = 0;
        LocalDate current = date;
        while (generated < count) {
            if (!skipSet.contains(current)) {
                TestDate td = new TestDate();
                td.setCourseRun(run);
                td.setScheduledAt(LocalDateTime.of(current, time));
                // Registration deadline: midnight before the test
                td.setRegistrationDeadline(LocalDateTime.of(current.minusDays(1), LocalTime.of(23, 59, 59)));
                testDateRepository.save(td);
                generated++;
            }
            current = current.plusWeeks(intervalWeeks);
        }

        redirectAttributes.addFlashAttribute("successMessage", "Created " + generated + " test dates.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/testdates";
    }

    // =========================================================================
    // Run overview
    // =========================================================================

    @GetMapping({"/courseruns/{id}/overview", "/courseruns/{id}/overview/"})
    public String runOverview(@PathVariable String slug,
                              @PathVariable Long id,
                              @RequestParam(required = false) String format,
                              @AuthenticationPrincipal UserDetails principal,
                              Model model,
                              HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Roster: exactly the participants enrolled in this run, excluding staff-role
        // users; Demo-run enrollments contribute to no overview at all.
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRun(run).stream()
                .filter(e -> !"demo".equalsIgnoreCase(run.getStatus()) && !e.getUser().isStaff())
                .sorted(Comparator.comparingInt(CourseRunEnrollment::getSequence))
                .toList();
        Map<Long, CourseUser> cuByUserId = new HashMap<>();
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
            cuByUserId.put(cu.getUser().getId(), cu);
        }
        List<CourseUser> roster = new ArrayList<>();
        for (CourseRunEnrollment enrollment : enrollments) {
            CourseUser cu = cuByUserId.get(enrollment.getUser().getId());
            if (cu != null) roster.add(cu);
        }
        List<ProgressService.ParticipantOverviewRow> rows = progressService.getInstructorOverview(course, roster);

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"run_overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Course runs,Units Completed,Tests Completed,Test failures,Open failures,Days since last attended,Registered ahead,Status");
            for (ProgressService.ParticipantOverviewRow row : rows) {
                writer.printf("%s,%s,%d,%d / %d,%d / %d,%d,%s,%s,%s,%s%n",
                        row.user().getDisplayName(), row.user().getEmail(),
                        row.courseRuns(),
                        row.unitsCompleted(), row.totalUnits(),
                        row.testsPassed(), row.totalTests(),
                        row.totalFailedSittings(),
                        row.openFailures() == null ? "" : String.valueOf(row.openFailures()),
                        row.daysSinceLastAttended() == null ? "" : String.valueOf(row.daysSinceLastAttended()),
                        row.registeredAhead() ? "Yes" : "",
                        row.status().label());
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("rows", rows);
        model.addAttribute("nextTestSummary", progressService.getNextTestSummary(course, rows));
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
    }

    // =========================================================================
    // Run enrollments
    // =========================================================================

    @GetMapping({"/courseruns/{id}/enrollments", "/courseruns/{id}/enrollments/"})
    public String runEnrollments(@PathVariable String slug,
                                 @PathVariable Long id,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireCourseAccess(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (!ctx.canInstruct()) {
            model.addAttribute("errorMessage", INSTRUCTORS_ONLY_MESSAGE);
        }

        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRun(run);
        enrollments.sort(Comparator.comparingInt(CourseRunEnrollment::getSequence));

        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);
        Map<Long, CourseUser> cuByUserId = new HashMap<>();
        for (CourseUser cu : participants) {
            cuByUserId.put(cu.getUser().getId(), cu);
        }
        List<CourseUser> enrolled = new ArrayList<>();
        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment enrollment : enrollments) {
            CourseUser cu = cuByUserId.get(enrollment.getUser().getId());
            if (cu != null) {
                enrolled.add(cu);
                enrolledUserIds.add(cu.getUser().getId());
            }
        }
        List<CourseUser> candidates = participants.stream()
                .filter(cu -> !enrolledUserIds.contains(cu.getUser().getId()))
                .toList();

        // Move destinations per enrolled participant: every other run of the course
        // they are not already enrolled in. No control is offered when there are none.
        List<CourseRun> allRuns = courseRunRepository.findByCourseOrderByStartDate(course);
        Map<Long, List<CourseRun>> moveOptions = new HashMap<>();
        for (CourseUser cu : enrolled) {
            Set<Long> enrolledRunIds = courseRunEnrollmentRepository
                    .findByUserAndCourseId(cu.getUser(), course.getId()).stream()
                    .map(e -> e.getCourseRun().getId())
                    .collect(java.util.stream.Collectors.toSet());
            List<CourseRun> options = allRuns.stream()
                    .filter(r -> !enrolledRunIds.contains(r.getId()))
                    .toList();
            if (!options.isEmpty()) {
                moveOptions.put(cu.getUser().getId(), options);
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrolled", enrolled);
        model.addAttribute("candidates", candidates);
        model.addAttribute("moveOptions", moveOptions);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("currentUser", user);
        return "courses/course_run_enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments/enroll")
    public String enrollInRun(@PathVariable String slug,
                              @PathVariable Long id,
                              @RequestParam(name = "course_user_id") Long courseUserId,
                              @AuthenticationPrincipal UserDetails principal,
                              RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireCourseAccess(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (!ctx.canInstruct()) {
            return refuseEnrollmentChange(redirectAttributes, slug, run.getId());
        }

        CourseUser cu = courseUserRepository.findWithUserById(courseUserId)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (courseRunEnrollmentRepository.findByUserAndCourseRun(cu.getUser(), run).isEmpty()) {
            long count = courseRunEnrollmentRepository.countByCourseRun(run);
            CourseRunEnrollment enrollment = new CourseRunEnrollment();
            enrollment.setUser(cu.getUser());
            enrollment.setCourseRun(run);
            enrollment.setSequence((int) count + 1);
            courseRunEnrollmentRepository.save(enrollment);
        }

        redirectAttributes.addFlashAttribute("successMessage", "Enrolled " + cu.getUser().getUsername() + " in " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + run.getId() + "/enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments/{userId}/remove")
    public String removeFromRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @PathVariable Long userId,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireCourseAccess(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (!ctx.canInstruct()) {
            return refuseEnrollmentChange(redirectAttributes, slug, run.getId());
        }

        CourseUser cu = courseUserRepository.findWithUserById(userId)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findByUserAndCourseRun(cu.getUser(), run)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        courseRunEnrollmentRepository.delete(enrollment);

        redirectAttributes.addFlashAttribute("successMessage", "Removed " + cu.getUser().getUsername() + " from " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + run.getId() + "/enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments/{userId}/move")
    @Transactional
    public String moveToRun(@PathVariable String slug,
                            @PathVariable Long id,
                            @PathVariable Long userId,
                            @RequestParam(name = "target_run_id") Long targetRunId,
                            @AuthenticationPrincipal UserDetails principal,
                            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireCourseAccess(ctx);

        CourseRun source = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (!ctx.canInstruct()) {
            return refuseEnrollmentChange(redirectAttributes, slug, source.getId());
        }

        CourseUser cu = courseUserRepository.findWithUserById(userId)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRun target = courseRunRepository.findWithCourseAndInstructorById(targetRunId)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (courseRunEnrollmentRepository.findByUserAndCourseRun(cu.getUser(), target).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    cu.getUser().getUsername() + " is already enrolled in " + target.getTitle() + ".");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + source.getId() + "/enrollments";
        }

        // Moving changes only the enrollment; every recorded result stays intact.
        courseRunEnrollmentRepository.findByUserAndCourseRun(cu.getUser(), source)
                .ifPresent(courseRunEnrollmentRepository::delete);

        long count = courseRunEnrollmentRepository.countByCourseRun(target);
        CourseRunEnrollment enrollment = new CourseRunEnrollment();
        enrollment.setUser(cu.getUser());
        enrollment.setCourseRun(target);
        enrollment.setSequence((int) count + 1);
        courseRunEnrollmentRepository.save(enrollment);

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + cu.getUser().getUsername() + " to " + target.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + source.getId() + "/enrollments";
    }

    // =========================================================================
    // Run form helpers
    // =========================================================================

    private String validateCourseRun(String semester, String normalizedStatus, String startDate, String endDate) {
        boolean isDemo = "demo".equals(normalizedStatus);
        if (!isDemo && semester != null && !semester.isBlank()
                && !SEMESTER_PATTERN.matcher(semester.trim()).matches()) {
            return "Semester must look like 2026-WS or 2026-SS.";
        }
        try {
            LocalDate start = LocalDate.parse(startDate.trim());
            LocalDate end = LocalDate.parse(endDate.trim());
            if (end.isBefore(start)) {
                return "End date must be on or after the start date.";
            }
        } catch (Exception e) {
            return "Start date and end date must be valid dates (yyyy-MM-dd).";
        }
        return null;
    }

    private void populateCourseRun(CourseRun run, Course course, String title, String semester,
                                   String studyProgram, String courseLevel, Long instructorId, String status,
                                   String startDate, String endDate, Integer weeks,
                                   String excludedWeeks, Integer testDateCount) {
        run.setCourse(course);
        run.setTitle(title == null || title.isBlank() ? "Untitled run" : title.trim());
        run.setSemester(blankToNull(semester));
        run.setStudyProgram(blankToNull(studyProgram));
        run.setCourseLevel(blankToNull(courseLevel));
        run.setInstructor(instructorId == null ? null : userRepository.findById(instructorId).orElse(null));
        run.setStatus(status);
        run.setStartDate(LocalDate.parse(startDate.trim()));
        run.setEndDate(LocalDate.parse(endDate.trim()));
        run.setWeeks(weeks == null || weeks <= 0 ? 12 : weeks);
        run.setExcludedWeeks(excludedWeeksToJSON(excludedWeeks));
        run.setTestDateCount(testDateCount == null || testDateCount <= 0 ? 6 : testDateCount);
    }

    private String blankToNull(String s) {
        if (s == null) return null;
        String t = s.trim();
        return t.isEmpty() ? null : t;
    }

    private String excludedWeeksToJSON(String raw) {
        if (raw == null || raw.isBlank()) return "[]";
        List<String> nums = new ArrayList<>();
        for (String s : raw.split("[,.\\s;]+")) {
            if (s.matches("\\d+")) nums.add(s);
        }
        return nums.isEmpty() ? "[]" : "[" + String.join(", ", nums) + "]";
    }

    private String weekJsonToRaw(String json) {
        if (json == null || json.isBlank()) return "";
        StringBuilder sb = new StringBuilder();
        java.util.regex.Matcher m = java.util.regex.Pattern.compile("\\d+").matcher(json);
        while (m.find()) {
            if (sb.length() > 0) sb.append(", ");
            sb.append(m.group());
        }
        return sb.toString();
    }

    private Map<String, String> formValues(String title, String semester, String studyProgram, String courseLevel,
                                           Object instructorId, String status, String startDate, String endDate,
                                           Object weeks, String excludedWeeks, Object testDateCount) {
        Map<String, String> v = new HashMap<>();
        v.put("title", title == null ? "" : title);
        v.put("semester", semester == null ? "" : semester);
        v.put("study_program", studyProgram == null ? "" : studyProgram);
        v.put("course_level", courseLevel == null ? "" : courseLevel);
        v.put("instructor", instructorId == null ? "" : String.valueOf(instructorId));
        v.put("status", status == null ? "active" : status);
        v.put("start_date", startDate == null ? "" : startDate.toString());
        v.put("end_date", endDate == null ? "" : endDate.toString());
        v.put("weeks", weeks == null ? "12" : String.valueOf(weeks));
        v.put("excluded_weeks", excludedWeeks == null ? "" : excludedWeeks);
        v.put("test_date_count", testDateCount == null ? "6" : String.valueOf(testDateCount));
        return v;
    }

    private Map<String, String> formValuesFromRun(CourseRun run) {
        return formValues(run.getTitle(), run.getSemester(), run.getStudyProgram(), run.getCourseLevel(),
                run.getInstructor() != null ? run.getInstructor().getId() : null,
                run.getStatus(), run.getStartDate().toString(), run.getEndDate().toString(),
                run.getWeeks(), weekJsonToRaw(run.getExcludedWeeks()), run.getTestDateCount());
    }

    // =========================================================================
    // Export test date registrations
    // =========================================================================

    @GetMapping("/test-dates/{id}/export")
    public void exportTestDate(@PathVariable String slug,
                               @PathVariable Long id,
                               @AuthenticationPrincipal UserDetails principal,
                               HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        response.setContentType("text/csv");
        String filename = "testdate_" + id + "_registrations.csv";
        response.setHeader("Content-Disposition", "attachment; filename=\"" + filename + "\"");
        PrintWriter writer = response.getWriter();
        writer.println("Name,Email,Test,Registered At");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");
        for (TestRegistration reg : registrations) {
            writer.printf("%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    reg.getRegisteredAt().format(fmt));
        }
    }

    // =========================================================================
    // Record test results
    // =========================================================================

    @GetMapping("/test-dates/{id}/results")
    @Transactional(readOnly = true)
    public String testResultsForm(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);
        Map<Long, TestResult> resultByRegistrationId = new HashMap<>();
        for (TestRegistration reg : registrations) {
            testResultRepository.findByTestRegistration(reg).ifPresent(r -> resultByRegistrationId.put(reg.getId(), r));
        }

        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);
        Map<Long, Long> nextUnpassedByUserId = new HashMap<>();
        for (CourseUser cu : participants) {
            Test next = nextUnpassedTest(course, cu.getUser(), tests);
            if (next != null) {
                nextUnpassedByUserId.put(cu.getUser().getId(), next.getId());
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("tests", tests);
        model.addAttribute("participants", participants);
        model.addAttribute("nextUnpassedByUserId", nextUnpassedByUserId);
        model.addAttribute("myRuns", myActiveRuns(course, user));
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    @PostMapping("/test-dates/{id}/results")
    public String recordTestResults(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @RequestParam Map<String, String> params,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);
        List<String> errors = new ArrayList<>();
        int saved = 0;

        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            if (attendedStr == null) continue;

            String scoreStr = params.get(prefix + "points");
            if (scoreStr != null && !scoreStr.isBlank()) {
                final Double score;
                try {
                    score = Double.parseDouble(scoreStr.trim());
                } catch (NumberFormatException e) {
                    errors.add("Score for " + reg.getUser().getDisplayName() + ": '" + scoreStr + "' is not a valid number.");
                    continue;
                }
                if (score < 0 || score > 100) {
                    errors.add("Score for " + reg.getUser().getDisplayName() + ": must be a percentage between 0 and 100 (got " + scoreStr + ").");
                    continue;
                }
            }

            TestResult result = testResultRepository.findByTestRegistration(reg)
                    .orElse(new TestResult());
            result.setTestRegistration(reg);
            result.setAttended("on".equals(attendedStr) || "true".equals(attendedStr));
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);

            if (scoreStr != null && !scoreStr.isBlank()) {
                result.setPercentage(Double.parseDouble(scoreStr.trim()));
            }

            String passedStr = params.get(prefix + "passed");
            if (passedStr != null && !passedStr.isBlank()) {
                result.setPassed("true".equals(passedStr) || "on".equals(passedStr));
            }

            String notes = params.get(prefix + "notes");
            result.setNotes(notes);

            testResultRepository.save(result);
            saved++;
        }

        if (!errors.isEmpty()) {
            redirectAttributes.addFlashAttribute("errorMessage", String.join(" ", errors));
        }
        if (saved > 0) {
            redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        }
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    // =========================================================================
    // Walk-in registration and test corrections on the record-results page
    // =========================================================================

    /**
     * The participant's next not-yet-passed test: the lowest-numbered test of the
     * course for which they have no passing result (attended and graded as passed).
     * A failed, missed or ungraded test does not count as passed. Returns {@code null}
     * when the participant has passed every test of the course.
     */
    private Test nextUnpassedTest(Course course, User user, List<Test> tests) {
        Set<Long> passedTestIds = new HashSet<>();
        for (TestRegistration tr : testRegistrationRepository.findByUserAndCourseId(user, course.getId())) {
            if ("demo".equalsIgnoreCase(tr.getTestDate().getCourseRun().getStatus())) {
                continue; // results recorded through demo runs contribute to no figure
            }
            Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
            boolean passing = result.isPresent() && result.get().isAttended()
                    && Boolean.TRUE.equals(result.get().getPassed());
            if (passing) {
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

    private Test resolveTargetTest(Course course, User participant, String testId,
                                   List<Test> tests, RedirectAttributes redirectAttributes) {
        if (testId != null && !testId.isBlank()) {
            for (Test test : tests) {
                if (test.getId().toString().equals(testId.trim())) {
                    return test;
                }
            }
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Unknown test for " + participant.getUsername() + "; choose one of the course's tests.");
            return null;
        }
        Test next = nextUnpassedTest(course, participant, tests);
        if (next == null) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " has no next not-yet-passed test, so please choose a test explicitly.");
        }
        return next;
    }

    @PostMapping("/test-dates/{id}/results/add-participant")
    @Transactional
    public String addWalkIn(@PathVariable String slug,
                            @PathVariable Long id,
                            @RequestParam(name = "participant") Long participantId,
                            @RequestParam(name = "test_id", required = false) String testId,
                            @AuthenticationPrincipal UserDetails principal,
                            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User participant = userRepository.findById(participantId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        boolean isParticipant = courseUserRepository.findByUserAndCourse(participant, course)
                .map(CourseUser::isParticipant).orElse(false);
        if (!isParticipant) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Participant not found");
        }

        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Test target = resolveTargetTest(course, participant, testId, tests, redirectAttributes);
        if (target == null) {
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        Optional<TestRegistration> existing =
                testRegistrationRepository.findByUserAndTestAndTestDate(participant, target, testDate);
        if (existing.isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already registered for " + target.getTitle()
                            + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        TestRegistration registration = new TestRegistration();
        registration.setUser(participant);
        registration.setTest(target);
        registration.setTestDate(testDate);
        testRegistrationRepository.save(registration);

        redirectAttributes.addFlashAttribute("successMessage",
                "Registered " + participant.getUsername() + " for " + target.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    @PostMapping("/test-dates/{id}/results/{regId}/change-test")
    @Transactional
    public String changeTest(@PathVariable String slug,
                             @PathVariable Long id,
                             @PathVariable Long regId,
                             @RequestParam(name = "test_id", required = false) String testId,
                             @AuthenticationPrincipal UserDetails principal,
                             RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        TestRegistration registration = testRegistrationRepository.findWithTestDateById(regId)
                .filter(r -> r.getTestDate().getId().equals(testDate.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User participant = registration.getUser();
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Test target = resolveTargetTest(course, participant, testId, tests, redirectAttributes);
        if (target == null) {
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        Optional<TestRegistration> existing =
                testRegistrationRepository.findByUserAndTestAndTestDate(participant, target, testDate);
        if (existing.isPresent() && !existing.get().getId().equals(registration.getId())) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already registered for " + target.getTitle()
                            + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }
        if (existing.isPresent()) {
            // Moving the registration back onto the very test it is already registered
            // for is a no-op; report it as an existing registration.
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already registered for " + target.getTitle()
                            + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Re-pointing the registration changes only its test; any already-recorded
        // result (attendance, score, pass/fail, note) stays intact on it.
        registration.setTest(target);
        testRegistrationRepository.save(registration);

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + participant.getUsername() + "\u2019s registration to " + target.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
