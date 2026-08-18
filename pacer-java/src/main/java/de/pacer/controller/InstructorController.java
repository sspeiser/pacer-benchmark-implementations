package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import de.pacer.service.ProgressService;
import de.pacer.web.CourseContext;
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
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
    private final UserRepository userRepository;
    private final ProgressService progressService;

    public InstructorController(CourseRepository courseRepository,
                                CourseUserRepository courseUserRepository,
                                CourseAccessRequestRepository accessRequestRepository,
                                UnitRepository unitRepository,
                                CourseRunRepository courseRunRepository,
                                CourseRunEnrollmentRepository courseRunEnrollmentRepository,
                                TestDateRepository testDateRepository,
                                TestRegistrationRepository testRegistrationRepository,
                                TestResultRepository testResultRepository,
                                UserRepository userRepository,
                                ProgressService progressService) {
        this.courseRepository = courseRepository;
        this.courseUserRepository = courseUserRepository;
        this.accessRequestRepository = accessRequestRepository;
        this.unitRepository = unitRepository;
        this.courseRunRepository = courseRunRepository;
        this.courseRunEnrollmentRepository = courseRunEnrollmentRepository;
        this.testDateRepository = testDateRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.testResultRepository = testResultRepository;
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
        Map<Long, String> statusLabels = new HashMap<>();
        for (CourseRun run : runs) {
            statusLabels.put(run.getId(), statusLabel(run));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("participantCount", participantCount);
        model.addAttribute("pendingRequests", pendingRequests);
        model.addAttribute("runs", runs);
        model.addAttribute("statusLabels", statusLabels);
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
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed");
            for (ProgressService.ParticipantOverviewRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed());
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("rows", rows);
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
    // Course runs
    // =========================================================================

    private List<CourseRun> filterAndSortRuns(Course course, User user,
                                              String statusFilter, String scope) {
        List<CourseRun> runs = new ArrayList<>(courseRunRepository.findByCourseOrderByStartDate(course));

        if (statusFilter != null && !statusFilter.isBlank() && !"all".equalsIgnoreCase(statusFilter)) {
            runs = new ArrayList<>(runs.stream()
                    .filter(r -> statusFilter.equalsIgnoreCase(r.getStatus()))
                    .toList());
        }
        if ("my".equalsIgnoreCase(scope)) {
            runs = new ArrayList<>(runs.stream()
                    .filter(r -> r.getInstructor() != null
                            && r.getInstructor().getId().equals(user.getId()))
                    .toList());
        }

        // Semester descending (unset last), then study program ascending,
        // then course level ascending.
        runs.sort(Comparator
                .comparing(InstructorController::semester, Comparator.nullsLast(Comparator.reverseOrder()))
                .thenComparing(InstructorController::studyProgram, Comparator.nullsLast(Comparator.naturalOrder()))
                .thenComparing(InstructorController::courseLevel, Comparator.nullsLast(Comparator.naturalOrder())));
        return runs;
    }

    private static String unset(String value) {
        return (value == null || value.isBlank()) ? null : value;
    }

    private static String studyProgram(CourseRun run) {
        return unset(run.getStudyProgram());
    }

    private static String courseLevel(CourseRun run) {
        return unset(run.getCourseLevel());
    }

    // Runs are sorted by semester descending; extract the semester key.
    private static String semester(CourseRun run) {
        return unset(run.getSemester());
    }

    // Badge text for a stored status value ("active" / "completed" / "demo").
    private static String statusLabel(CourseRun run) {
        String status = run.getStatus();
        if (status == null) return "—";
        return switch (status.toLowerCase()) {
            case "active" -> "Active";
            case "completed" -> "Completed";
            case "demo" -> "Demo";
            default -> status;
        };
    }

    private List<User> runInstructorCandidates(Course course) {
        // Every staff user of the application, together with every instructor of
        // the course (deduplicated, order preserved).
        Map<Long, User> candidates = new LinkedHashMap<>();
        for (User u : userRepository.findAll()) {
            if (u.isStaff()) {
                candidates.putIfAbsent(u.getId(), u);
            }
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            candidates.putIfAbsent(cu.getUser().getId(), cu.getUser());
        }
        return new ArrayList<>(candidates.values());
    }

    private static String semesterError(String semester, String status) {
        if (semester == null || semester.isBlank()) {
            return null; // An unset semester is surfaced as "Needs review", not rejected.
        }
        if ("demo".equalsIgnoreCase(status)) {
            return null; // Demo runs are exempt from the semester format rule.
        }
        if (!semester.matches("\\d{4}-(SS|WS)")) {
            return "Semester must look like 2026-WS or 2026-SS.";
        }
        return null;
    }

    private static String excludedWeeksToJson(String input) {
        if (input == null || input.isBlank()) {
            return "[]";
        }
        List<Integer> weeks = new ArrayList<>();
        for (String s : input.split("[,\\s]+")) {
            s = s.trim();
            if (s.isEmpty()) continue;
            try {
                weeks.add(Integer.parseInt(s));
            } catch (NumberFormatException ignored) {}
        }
        return weeks.stream().map(String::valueOf)
                .collect(java.util.stream.Collectors.joining(", ", "[", "]"));
    }

    @GetMapping({"/courseruns", "/courseruns/"})
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(name = "status", required = false) String statusFilter,
                                 @RequestParam(name = "scope", required = false) String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs = filterAndSortRuns(course, user, statusFilter, scope);
        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Long> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            testDateCounts.put(run.getId(), (long) testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
        }

        Map<Long, String> statusLabels = new HashMap<>();
        for (CourseRun run : runs) {
            statusLabels.put(run.getId(), statusLabel(run));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("statusLabels", statusLabels);
        model.addAttribute("statusFilter", (statusFilter == null || statusFilter.isBlank()) ? "all" : statusFilter.toLowerCase());
        model.addAttribute("scope", "my".equalsIgnoreCase(scope) ? "my" : "all");
        model.addAttribute("currentUser", user);
        return "courses/course_runs";
    }

    // =========================================================================
    // Course run create / edit
    // =========================================================================

    @GetMapping({"/courseruns/new", "/courseruns/new/"})
    public String newCourseRunForm(@PathVariable String slug,
                                   @AuthenticationPrincipal UserDetails principal,
                                   Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = new CourseRun();
        run.setCourse(course);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("heading", "Create course run");
        model.addAttribute("action", "/courses/" + slug + "/instructor/courseruns/new");
        model.addAttribute("candidates", runInstructorCandidates(course));
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping({"/courseruns/new", "/courseruns/new/"})
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(name = "semester", required = false) String semester,
                                  @RequestParam(name = "study_program", required = false) String studyProgram,
                                  @RequestParam(name = "course_level", required = false) String courseLevel,
                                  @RequestParam(name = "instructor", required = false) Long instructorId,
                                  @RequestParam(name = "status", defaultValue = "active") String status,
                                  @RequestParam(name = "start_date") String startDate,
                                  @RequestParam(name = "end_date") String endDate,
                                  @RequestParam(name = "weeks", defaultValue = "12") int weeks,
                                  @RequestParam(name = "excluded_weeks", required = false) String excludedWeeks,
                                  @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Draft carrying the submitted values, used both to persist and to
        // re-render the form when validation fails.
        CourseRun draft = new CourseRun();
        draft.setCourse(course);
        draft.setTitle(title == null ? "" : title.trim());
        draft.setSemester(blankToNull(semester));
        draft.setStudyProgram(blankToNull(studyProgram));
        draft.setCourseLevel(blankToNull(courseLevel));
        if (instructorId != null) {
            draft.setInstructor(userRepository.findById(instructorId).orElse(null));
        }
        draft.setStatus(status == null || status.isBlank() ? "active" : status.trim().toLowerCase());
        draft.setWeeks(weeks);
        draft.setExcludedWeeks(excludedWeeksToJson(excludedWeeks));
        draft.setTestDateCount(testDateCount);

        String error = null;
        try {
            draft.setStartDate(LocalDate.parse(startDate));
            draft.setEndDate(LocalDate.parse(endDate));
        } catch (Exception e) {
            error = "Start date and end date must be valid dates.";
        }
        if (error == null) {
            error = semesterError(draft.getSemester(), draft.getStatus());
        }
        if (draft.getTitle() == null || draft.getTitle().isBlank()) {
            error = "Title is required.";
        }

        if (error != null) {
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("run", draft);
            model.addAttribute("heading", "Create course run");
            model.addAttribute("action", "/courses/" + slug + "/instructor/courseruns/new");
            model.addAttribute("candidates", runInstructorCandidates(course));
            model.addAttribute("errorMessage", error);
            model.addAttribute("currentUser", user);
            return "courses/course_run_form";
        }

        courseRunRepository.save(draft);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    @GetMapping({"/courseruns/{id}/edit", "/courseruns/{id}/edit/"})
    public String editCourseRunForm(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<User> candidates = runInstructorCandidates(course);
        if (run.getInstructor() != null && candidates.stream().noneMatch(c -> c.getId().equals(run.getInstructor().getId()))) {
            candidates.add(0, run.getInstructor());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("heading", "Edit course run");
        model.addAttribute("action", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit");
        model.addAttribute("candidates", candidates);
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping({"/courseruns/{id}/edit", "/courseruns/{id}/edit/"})
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam String title,
                                  @RequestParam(name = "semester", required = false) String semester,
                                  @RequestParam(name = "study_program", required = false) String studyProgram,
                                  @RequestParam(name = "course_level", required = false) String courseLevel,
                                  @RequestParam(name = "instructor", required = false) Long instructorId,
                                  @RequestParam(name = "status", defaultValue = "active") String status,
                                  @RequestParam(name = "start_date") String startDate,
                                  @RequestParam(name = "end_date") String endDate,
                                  @RequestParam(name = "weeks", defaultValue = "12") int weeks,
                                  @RequestParam(name = "excluded_weeks", required = false) String excludedWeeks,
                                  @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        run.setTitle(title == null ? "" : title.trim());
        run.setSemester(blankToNull(semester));
        run.setStudyProgram(blankToNull(studyProgram));
        run.setCourseLevel(blankToNull(courseLevel));
        run.setInstructor(instructorId != null ? userRepository.findById(instructorId).orElse(null) : null);
        run.setStatus(status == null || status.isBlank() ? "active" : status.trim().toLowerCase());
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeksToJson(excludedWeeks));
        run.setTestDateCount(testDateCount);

        String error = null;
        try {
            run.setStartDate(LocalDate.parse(startDate));
            run.setEndDate(LocalDate.parse(endDate));
        } catch (Exception e) {
            error = "Start date and end date must be valid dates.";
        }
        if (error == null) {
            error = semesterError(run.getSemester(), run.getStatus());
        }
        if (run.getTitle() == null || run.getTitle().isBlank()) {
            error = "Title is required.";
        }

        if (error != null) {
            List<User> candidates = runInstructorCandidates(course);
            if (run.getInstructor() != null && candidates.stream().noneMatch(c -> c.getId().equals(run.getInstructor().getId()))) {
                candidates.add(0, run.getInstructor());
            }
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("run", run);
            model.addAttribute("heading", "Edit course run");
            model.addAttribute("action", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit");
            model.addAttribute("candidates", candidates);
            model.addAttribute("errorMessage", error);
            model.addAttribute("currentUser", user);
            return "courses/course_run_form";
        }

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    private static String blankToNull(String value) {
        return (value == null || value.isBlank()) ? null : value.trim();
    }

    // =========================================================================
    // Run test dates
    // =========================================================================

    @GetMapping({"/courseruns/{id}/testdates", "/courseruns/{id}/testdates/"})
    public String runTestDates(@PathVariable String slug,
                               @PathVariable Long id,
                               @AuthenticationPrincipal UserDetails principal,
                               Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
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
        model.addAttribute("testDates", testDates);
        model.addAttribute("registrationCounts", registrationCounts);
        model.addAttribute("currentUser", user);
        return "courses/run_test_dates";
    }

    @GetMapping({"/courseruns/{id}/schedule", "/courseruns/{id}/schedule/"})
    public String courseRunSchedule(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRun(run);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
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

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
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
                                  @RequestParam(required = false) String skipDates,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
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

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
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
        List<String> scoreErrors = new ArrayList<>();
        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            if (attendedStr == null) continue;

            TestResult result = testResultRepository.findByTestRegistration(reg)
                    .orElse(new TestResult());
            result.setTestRegistration(reg);
            result.setAttended("on".equals(attendedStr) || "true".equals(attendedStr));
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);

            String scoreStr = params.get(prefix + "points");
            if (scoreStr != null && !scoreStr.isBlank()) {
                Double percentage = null;
                try {
                    percentage = Double.parseDouble(scoreStr.trim());
                } catch (NumberFormatException ignored) {}
                if (percentage == null || Double.isNaN(percentage) || Double.isInfinite(percentage)
                        || percentage < 0 || percentage > 100) {
                    scoreErrors.add(scoreStr.trim() + " is not a valid score for " + reg.getUser().getDisplayName() +
                            ": scores must be a percentage between 0 and 100. The score was not saved.");
                } else {
                    result.setPercentage(percentage);
                }
            }

            String passedStr = params.get(prefix + "passed");
            if (passedStr != null && !passedStr.isBlank()) {
                result.setPassed("true".equals(passedStr) || "on".equals(passedStr));
            }

            String notes = params.get(prefix + "notes");
            result.setNotes(notes);

            testResultRepository.save(result);
        }

        if (!scoreErrors.isEmpty()) {
            redirectAttributes.addFlashAttribute("errorMessage", String.join(" ", scoreErrors));
        } else {
            redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        }
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
