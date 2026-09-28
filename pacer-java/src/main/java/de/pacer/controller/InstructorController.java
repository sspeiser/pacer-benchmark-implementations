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
import java.util.regex.Pattern;

@Controller
@RequestMapping("/courses/{slug}/instructor")
public class InstructorController {

    private final CourseRepository courseRepository;
    private final CourseUserRepository courseUserRepository;
    private final CourseAccessRequestRepository accessRequestRepository;
    private final UnitRepository unitRepository;
    private final UnitProgressRepository unitProgressRepository;
    private final TestResultRepository testResultRepository;
    private final CourseRunRepository courseRunRepository;
    private final CourseRunEnrollmentRepository courseRunEnrollmentRepository;
    private final TestDateRepository testDateRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestRepository testRepository;
    private final UserRepository userRepository;
    private final ProgressService progressService;

    public InstructorController(CourseRepository courseRepository,
                                CourseUserRepository courseUserRepository,
                                CourseAccessRequestRepository accessRequestRepository,
                                UnitRepository unitRepository,
                                UnitProgressRepository unitProgressRepository,
                                TestResultRepository testResultRepository,
                                CourseRunRepository courseRunRepository,
                                CourseRunEnrollmentRepository courseRunEnrollmentRepository,
                                TestDateRepository testDateRepository,
                                TestRegistrationRepository testRegistrationRepository,
                                TestRepository testRepository,
                                UserRepository userRepository,
                                ProgressService progressService) {
        this.courseRepository = courseRepository;
        this.courseUserRepository = courseUserRepository;
        this.accessRequestRepository = accessRequestRepository;
        this.unitRepository = unitRepository;
        this.unitProgressRepository = unitProgressRepository;
        this.testResultRepository = testResultRepository;
        this.courseRunRepository = courseRunRepository;
        this.courseRunEnrollmentRepository = courseRunEnrollmentRepository;
        this.testDateRepository = testDateRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.testRepository = testRepository;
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

    /** Returns null if the user may modify enrollments, otherwise returns the refusal message. */
    private String requireEnrollmentModifiable(CourseContext ctx, RedirectAttributes redirectAttributes) {
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", "Only instructors can change enrollments.");
            return "Only instructors can change enrollments.";
        }
        return null;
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
            writer.println("Name,Course runs,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed");
            for (ProgressService.ParticipantOverviewRow row : rows) {
                writer.printf("%s,%d,%s,%s,%d,%d,%d,%d,%d,%d,%d%n",
                        row.user().getDisplayName(), row.courseRunsCount(), row.user().getEmail(), row.pace(),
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

    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");
    private static final String SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS.";

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(name = "status", defaultValue = "all") String statusFilter,
                                 @RequestParam(name = "scope", defaultValue = "all") String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs = new ArrayList<>(courseRunRepository.findByCourseWithInstructor(course));

        if (!"all".equalsIgnoreCase(statusFilter)) {
            runs.removeIf(r -> !statusFilter.equalsIgnoreCase(r.getStatus()));
        }
        if ("my".equalsIgnoreCase(scope)) {
            runs.removeIf(r -> r.getInstructor() == null || !r.getInstructor().getId().equals(user.getId()));
        }

        // Sort: semester descending (newest first, unset last), then study
        // program ascending, then course level ascending.
        runs.sort(Comparator
                .comparing(CourseRun::getSemester, Comparator.nullsLast(Comparator.reverseOrder()))
                .thenComparing(CourseRun::getStudyProgram, Comparator.nullsLast(Comparator.naturalOrder()))
                .thenComparing(CourseRun::getCourseLevel, Comparator.nullsLast(Comparator.naturalOrder())));

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        Map<Long, String> instructorNames = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            testDateCounts.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
            if (run.getInstructor() != null) {
                instructorNames.put(run.getId(), run.getInstructor().getUsername());
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("instructorNames", instructorNames);
        model.addAttribute("statusFilter", statusFilter);
        model.addAttribute("scope", scope);
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course run create / edit
    // =========================================================================

    private List<User> instructorCandidates(Course course, User assigned) {
        Map<Long, User> byId = new LinkedHashMap<>();
        for (User u : userRepository.findByIsStaffTrue()) {
            byId.put(u.getId(), u);
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            byId.put(cu.getUser().getId(), cu.getUser());
        }
        if (assigned != null) {
            byId.putIfAbsent(assigned.getId(), assigned);
        }
        List<User> list = new ArrayList<>(byId.values());
        list.sort(Comparator.comparing(User::getUsername, String.CASE_INSENSITIVE_ORDER));
        return list;
    }

    private Map<String, String> formData(CourseRun run) {
        Map<String, String> form = new LinkedHashMap<>();
        form.put("title", run.getTitle());
        form.put("semester", run.getSemester());
        form.put("studyProgram", run.getStudyProgram());
        form.put("courseLevel", run.getCourseLevel());
        form.put("instructorId", run.getInstructor() == null ? null : run.getInstructor().getId().toString());
        form.put("status", run.getStatus() == null ? "active" : run.getStatus());
        form.put("startDate", run.getStartDate() == null ? null : run.getStartDate().toString());
        form.put("endDate", run.getEndDate() == null ? null : run.getEndDate().toString());
        form.put("weeks", String.valueOf(run.getWeeks()));
        form.put("excludedWeeks", run.getExcludedWeeks());
        form.put("testDateCount", String.valueOf(run.getTestDateCount()));
        return form;
    }

    /** Rebuilds the form view map from raw submitted params, to redisplay after a rejection. */
    private Map<String, String> formFromParams(Map<String, String> params) {
        Map<String, String> form = new LinkedHashMap<>();
        form.put("title", params.get("title"));
        form.put("semester", params.get("semester"));
        form.put("studyProgram", params.get("study_program"));
        form.put("courseLevel", params.get("course_level"));
        form.put("instructorId", params.get("instructor"));
        form.put("status", params.getOrDefault("status", "active"));
        form.put("startDate", params.get("start_date"));
        form.put("endDate", params.get("end_date"));
        form.put("weeks", params.getOrDefault("weeks", "12"));
        form.put("excludedWeeks", params.get("excluded_weeks"));
        form.put("testDateCount", params.getOrDefault("test_date_count", "6"));
        return form;
    }

    @GetMapping("/courseruns/new")
    public String newCourseRunForm(@PathVariable String slug,
                                   @AuthenticationPrincipal UserDetails principal,
                                   Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = new CourseRun();
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("form", formData(run));
        model.addAttribute("candidates", instructorCandidates(course, null));
        model.addAttribute("heading", "Create course run");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new/");
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/new")
    @Transactional
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam Map<String, String> params,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = new CourseRun();
        run.setCourse(course);
        String error = applyForm(run, params, course);
        if (error != null) {
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("form", formFromParams(params));
            model.addAttribute("candidates", instructorCandidates(course, null));
            model.addAttribute("heading", "Create course run");
            model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new/");
            model.addAttribute("errorMessage", error);
            model.addAttribute("currentUser", user);
            return "courses/course_run_form";
        }
        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
    }

    @GetMapping("/courseruns/{id}/edit")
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

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("form", formData(run));
        model.addAttribute("candidates", instructorCandidates(course, run.getInstructor()));
        model.addAttribute("heading", "Edit course run");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit/");
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/{id}/edit")
    @Transactional
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam Map<String, String> params,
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

        String error = applyForm(run, params, course);
        if (error != null) {
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("form", formFromParams(params));
            model.addAttribute("candidates", instructorCandidates(course, run.getInstructor()));
            model.addAttribute("heading", "Edit course run");
            model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit/");
            model.addAttribute("errorMessage", error);
            model.addAttribute("currentUser", user);
            return "courses/course_run_form";
        }
        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
    }

    /**
     * Applies submitted form values to the run. Returns an error message if the
     * submission is rejected (and leaves the run unsaved), or null on success.
     */
    private String applyForm(CourseRun run, Map<String, String> params, Course course) {
        String status = trimToNull(params.get("status"));
        if (status == null) status = "active";
        status = status.toLowerCase();

        // The semester format rule rejects a malformed value. An unset semester is
        // left as-is (it stays an unfilled identity attribute, not a format error);
        // a Demo run is exempt from the rule entirely (Requirement 7).
        String semester = trimToNull(params.get("semester"));
        if (!"demo".equals(status) && semester != null && !SEMESTER_PATTERN.matcher(semester).matches()) {
            return SEMESTER_ERROR;
        }

        run.setTitle(orEmpty(params.get("title")));
        run.setSemester(semester);
        run.setStudyProgram(trimToNull(params.get("study_program")));
        run.setCourseLevel(trimToNull(params.get("course_level")));
        run.setStatus(status);

        String instructorId = trimToNull(params.get("instructor"));
        if (instructorId == null) {
            run.setInstructor(null);
        } else {
            userRepository.findById(Long.parseLong(instructorId)).ifPresent(run::setInstructor);
        }

        String startDate = trimToNull(params.get("start_date"));
        if (startDate != null) run.setStartDate(LocalDate.parse(startDate));
        String endDate = trimToNull(params.get("end_date"));
        if (endDate != null) run.setEndDate(LocalDate.parse(endDate));

        String weeks = trimToNull(params.get("weeks"));
        if (weeks != null) run.setWeeks(Integer.parseInt(weeks));

        String excluded = trimToNull(params.get("excluded_weeks"));
        run.setExcludedWeeks(normalizeExcludedWeeks(excluded));

        String testDateCount = trimToNull(params.get("test_date_count"));
        if (testDateCount != null) run.setTestDateCount(Integer.parseInt(testDateCount));

        // Start/end dates are not identity attributes and a run may be created
        // without them; the columns are non-null, so fall back to sensible values
        // rather than reject the run.
        if (run.getStartDate() == null) run.setStartDate(LocalDate.now());
        if (run.getEndDate() == null) run.setEndDate(run.getStartDate().plusWeeks(Math.max(run.getWeeks(), 1)));

        return null;
    }

    private static String trimToNull(String s) {
        if (s == null) return null;
        String t = s.trim();
        return t.isEmpty() ? null : t;
    }

    private static String orEmpty(String s) {
        return s == null ? "" : s.trim();
    }

    private static String normalizeExcludedWeeks(String raw) {
        if (raw == null) return "[]";
        List<String> nums = new ArrayList<>();
        for (String part : raw.split("[,\\s\\[\\]]+")) {
            String p = part.trim();
            if (p.isEmpty()) continue;
            try {
                nums.add(String.valueOf(Integer.parseInt(p)));
            } catch (NumberFormatException ignored) {}
        }
        return "[" + String.join(", ", nums) + "]";
    }

    @GetMapping("/courseruns/{id}/schedule")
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
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);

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
    // Course-run overview (participants scoped to one run)
    // =========================================================================

    private CourseRun resolveRun(Long id, Course course) {
        return courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
    }

    /** The course-users backing this run's enrolled participants, with their real user loaded. */
    private List<CourseUser> runParticipants(CourseRun run, Course course) {
        List<CourseUser> participants = new ArrayList<>();
        for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByCourseRunWithUser(run)) {
            User u = e.getUser();

            // Requirement 6: staff-role users never appear on any overview
            if (u.isStaff()) continue;

            CourseUser existing = courseUserRepository.findByUserAndCourse(u, course).orElse(null);
            CourseUser cu = new CourseUser();
            cu.setUser(u);
            cu.setCourse(course);
            cu.setPace(existing != null ? existing.getPace() : "normal");
            participants.add(cu);
        }
        return participants;
    }

    @GetMapping("/courseruns/{id}/overview")
    public String courseRunOverview(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @RequestParam(required = false) String format,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model,
                                    HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = resolveRun(id, course);

        // Get the participant users (not CourseUser wrapper) for the new method
        List<User> participantUsers = new ArrayList<>();
        for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByCourseRunWithUser(run)) {
            User u = e.getUser();
            if (!u.isStaff()) { // staff excluded from overview
                participantUsers.add(u);
            }
        }

        List<ProgressService.CourseRunParticipantRow> rows = progressService.getCourseRunOverviewRows(course, run, participantUsers);

        // Requirement 6: Next-test summary table
        List<ProgressService.NextTestSummaryRow> summary = progressService.getCourseRunNextTestSummary(course, rows);

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Course runs,Email,Units Completed,Total Units,Tests Registered,Tests Passed,Test Failures,Open Failures,Days Since Last Attended,Registered Ahead,Status");
            for (ProgressService.CourseRunParticipantRow row : rows) {
                String openFailures = row.openFailures() == null ? "—" : String.valueOf(row.openFailures());
                String daysSinceLastAttended = row.daysSinceLastAttended() == null ? "—" : String.valueOf(row.daysSinceLastAttended());
                writer.printf("%s,%d,%s,%d,%d,%d,%d,%d,%s,%s,%s,%s%n",
                        row.user().getDisplayName(), row.courseRunsCount(), row.user().getEmail(),
                        row.unitsCompleted(), row.totalUnits(),
                        row.testsRegistered(), row.testsPassed(),
                        row.testFailures(), openFailures, daysSinceLastAttended,
                        row.registeredAhead() ? "✓" : "",
                        row.status().label());
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("rows", rows);
        model.addAttribute("summary", summary);
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
    }

    // =========================================================================
    // Course-run enrollments (enroll / remove participants of one run)
    // =========================================================================

    @GetMapping("/courseruns/{id}/enrollments")
    public String courseRunEnrollments(@PathVariable String slug,
                                       @PathVariable Long id,
                                       @AuthenticationPrincipal UserDetails principal,
                                       Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);

        // Allow viewing for any course participant (including instructors/staff)
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Access denied");
        }

        CourseRun run = resolveRun(id, course);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment e : enrollments) enrolledUserIds.add(e.getUser().getId());

        List<CourseUser> available = new ArrayList<>();
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
            if (!enrolledUserIds.contains(cu.getUser().getId())) available.add(cu);
        }

        // Prepare move-target options per enrolled user (only runs they're not already in)
        Map<Long, List<CourseRun>> moveTargets = new HashMap<>();
        for (CourseRunEnrollment en : enrollments) {
            List<CourseRun> targets = courseRunEnrollmentRepository.findRunsUserNotEnrolledIn(en.getUser(), course.getId());
            moveTargets.put(en.getUser().getId(), targets);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("available", available);
        model.addAttribute("moveTargets", moveTargets);
        model.addAttribute("canModifyEnrollments", ctx.canInstruct());
        model.addAttribute("currentUser", user);
        return "courses/course_run_enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments/enroll")
    @Transactional
    public String enrollInRun(@PathVariable String slug,
                              @PathVariable Long id,
                              @RequestParam("course_user_id") Long courseUserId,
                              @AuthenticationPrincipal UserDetails principal,
                              RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);

        String refusal = requireEnrollmentModifiable(ctx, redirectAttributes);
        if (refusal != null) {
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun run = resolveRun(id, course);
        CourseUser cu = courseUserRepository.findById(courseUserId)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        User target = cu.getUser();

        if (courseRunEnrollmentRepository.findByUserAndCourseRun(target, run).isEmpty()) {
            long count = courseRunEnrollmentRepository.countByCourseRun(run);
            CourseRunEnrollment enrollment = new CourseRunEnrollment();
            enrollment.setUser(target);
            enrollment.setCourseRun(run);
            enrollment.setSequence((int) count + 1);
            courseRunEnrollmentRepository.save(enrollment);
        }
        redirectAttributes.addFlashAttribute("successMessage",
                "Enrolled " + target.getUsername() + " in " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    @PostMapping("/courseruns/{id}/enrollments/{enrollmentId}/remove")
    @Transactional
    public String removeFromRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @PathVariable Long enrollmentId,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);

        String refusal = requireEnrollmentModifiable(ctx, redirectAttributes);
        if (refusal != null) {
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun run = resolveRun(id, course);
        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        String username = enrollment.getUser().getUsername();
        courseRunEnrollmentRepository.delete(enrollment);
        redirectAttributes.addFlashAttribute("successMessage",
                "Removed " + username + " from " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    // =========================================================================
    // Move participant to another run (preserves all historical test results)
    // =========================================================================

    @PostMapping("/courseruns/{id}/move")
    @Transactional
    public String moveParticipant(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam("user_id") Long userId,
                                  @RequestParam("target_run_id") Long targetRunId,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);

        String refusal = requireEnrollmentModifiable(ctx, redirectAttributes);
        if (refusal != null) {
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun sourceRun = resolveRun(id, course);
        CourseRun targetRun = resolveRun(targetRunId, course);

        User participant = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Remove enrollment from source run
        CourseRunEnrollment sourceEnrollment = courseRunEnrollmentRepository.findByUserAndCourseRun(participant, sourceRun)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        courseRunEnrollmentRepository.delete(sourceEnrollment);

        // Add enrollment to target run (if not already enrolled there)
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(participant, targetRun).isEmpty()) {
            long count = courseRunEnrollmentRepository.countByCourseRun(targetRun);
            CourseRunEnrollment newEnrollment = new CourseRunEnrollment();
            newEnrollment.setUser(participant);
            newEnrollment.setCourseRun(targetRun);
            newEnrollment.setSequence((int) count + 1);
            courseRunEnrollmentRepository.save(newEnrollment);
        }

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + participant.getUsername() + " to " + targetRun.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    // =========================================================================
    // Test dates page (per run)
    // =========================================================================

    @GetMapping("/courseruns/{id}/testdates")
    public String courseRunTestDates(@PathVariable String slug,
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
        return "courses/course_run_testdates";
    }

    // =========================================================================
    // Test date creation
    // =========================================================================

    @PostMapping("/courseruns/{id}/create-test-dates")
    @Transactional
    public String createTestDates(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam("first_date") String firstDate,
                                  @RequestParam("first_time") String firstTime,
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
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/testdates/";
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
        writer.println("Name,Email,Test,Registered At,Percentage");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");
        for (TestRegistration reg : registrations) {
            Double percentage = testResultRepository.findByTestRegistration(reg)
                    .map(TestResult::getPercentage).orElse(null);
            writer.printf("%s,%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    reg.getRegisteredAt().format(fmt),
                    percentage == null ? "" : percentage.toString());
        }
    }

        // =========================================================================
    // Record test results
    // =========================================================================

    /**
     * Given a user and course, find the participant's next not-yet-passed test.
     * Returns null if the participant has passed every test or no tests exist.
     */
    private Test nextPageTest(User participant, Course course) {
        Set<Long> passedIds = testResultRepository.findPassedTestIdsByUserAndCourseExcludingDemo(participant, course.getId());
        List<Test> allTests = testRepository.findByCourseOrderByRunningNumber(course);
        for (Test t : allTests) {
            if (!passedIds.contains(t.getId())) {
                return t;
            }
        }
        return null;  // passed every test
    }

    /** Set of user IDs already registered for this test date. */
    private Set<Long> registeredUserIds(TestDate testDate) {
        Set<Long> ids = new HashSet<>();
        for (TestRegistration reg : testRegistrationRepository.findByTestDateWithDetails(testDate)) {
            ids.add(reg.getUser().getId());
        }
        return ids;
    }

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

        // All tests of the course (for changing a registration's test)
        List<Test> allTests = testRepository.findByCourseOrderByRunningNumber(course);

        // Course participants (available for walking in; duplicates checked backend-side)
        List<CourseUser> allParticipants = courseUserRepository.findParticipantsByCourse(course);
        Map<User, Test> nextNotPassed = new LinkedHashMap<>();
        for (CourseUser cu : allParticipants) {
            User p = cu.getUser();
            Test nxt = nextPageTest(p, course);
            nextNotPassed.putIfAbsent(p, nxt);
        }

        // Also compute next-not-passed for registered participants (for Change Test dropdown defaults)
        Map<Long, Test> regNextNotPassed = new LinkedHashMap<>();
        for (TestRegistration reg : registrations) {
            Test nxt = nextPageTest(reg.getUser(), course);
            regNextNotPassed.put(reg.getId(), nxt);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("allTests", allTests);
        model.addAttribute("availableParticipants", nextNotPassed.keySet());
        model.addAttribute("nextNotPassedMap", nextNotPassed);
        model.addAttribute("regNextNotPassed", regNextNotPassed);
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
        List<String> rejected = new ArrayList<>();
        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            // Use hidden field to track whether attendance was explicitly touched
            String attendedHidden = params.get(prefix + "attended_hidden");
            String percentageStr = params.get(prefix + "percentage");
            String passedStr = params.get(prefix + "passed");
            String notesStr = params.get(prefix + "notes");

            boolean hasPercentage = percentageStr != null && !percentageStr.isBlank();
            boolean hasPassed = passedStr != null && !passedStr.isBlank();

            // Only save if something was modified on this row
            if (!hasPercentage && !hasPassed && attendedHidden == null) {
                continue;
            }

            TestResult result = testResultRepository.findByTestRegistration(reg)
                    .orElse(new TestResult());
            result.setTestRegistration(reg);
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);

            // Attendance: only set if checkbox was touched (indicated by hidden field present)
            if (attendedHidden != null) {
                result.setAttended("on".equals(attendedStr) || "true".equals(attendedStr));
            }

            // Percentage: only set/changed when explicitly entered
            if (hasPercentage) {
                try {
                    Double percentage = Double.parseDouble(percentageStr.trim().replace(',', '.'));
                    if (percentage < 0 || percentage > 100) {
                        rejected.add(reg.getUser().getDisplayName() + " (\"" + percentageStr.trim() + "\")");
                        continue;
                    }
                    result.setPercentage(percentage);
                } catch (NumberFormatException ignored) {
                    rejected.add(reg.getUser().getDisplayName() + " (invalid score format)");
                    continue;
                }
            }

            // Passed: only set when explicitly chosen (not empty)
            if (hasPassed) {
                result.setPassed("true".equals(passedStr));
            }

            // Notes: always update with the submitted value
            result.setNotes(notesStr != null ? notesStr : "");

            testResultRepository.save(result);
        }

        if (!rejected.isEmpty()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Score must be a percentage between 0 and 100 — not saved for: "
                            + String.join(", ", rejected) + ".");
        } else {
            redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        }
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    // =========================================================================
    // Add walk-in (register participant who was not registered)
    // =========================================================================

    @PostMapping("/test-dates/{id}/add-participant")
    @Transactional
    public String addWalkIn(@PathVariable String slug,
                            @PathVariable Long id,
                            @RequestParam("participant_id") Long participantId,
                            @RequestParam(name = "test_id", required = false) String testIdStr,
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

        // Determine the test to register for
        Test targetTest;
        if (testIdStr != null && !testIdStr.isBlank()) {
            targetTest = testRepository.findById(Long.parseLong(testIdStr))
                    .filter(t -> t.getCourse().getId().equals(course.getId()))
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Test not found"));
        } else {
            // Default to next not-yet-passed test
            Test defaultTest = nextPageTest(participant, course);
            if (defaultTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "No default test available for " + participant.getUsername()
                                + ". Please select a specific test.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
            targetTest = defaultTest;
        }

        // Check for duplicate registration using explicit JPQL (avoids all proxy issues)
        Optional<TestRegistration> existing = testRegistrationRepository
                .findDuplicateByUserAndTest(participant.getId(), targetTest.getId(), testDate.getId());
        if (existing.isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already registered for "
                            + targetTest.getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Create the registration
        TestRegistration reg = new TestRegistration();
        reg.setUser(participant);
        reg.setTest(targetTest);
        reg.setTestDate(testDate);
        reg.setRegisteredAt(LocalDateTime.now());
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                participant.getUsername() + " registered for " + targetTest.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    // =========================================================================
    // Change a registration's test (same date, different test)
    // =========================================================================

    @PostMapping("/test-dates/{id}/change-test")
    @Transactional
    public String changeRegistrationTest(@PathVariable String slug,
                                         @PathVariable Long id,
                                         @RequestParam("registration_id") Long registrationId,
                                         @RequestParam(name = "new_test_id", required = false) String newTestIdStr,
                                         @AuthenticationPrincipal UserDetails principal,
                                         RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        TestRegistration reg = testRegistrationRepository.findById(registrationId)
                .filter(r -> r.getTestDate().getId().equals(testDate.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Registration not found"));

        // Determine the target test: explicit choice, or next not-yet-passed
        Test newTest;
        if (newTestIdStr != null && !newTestIdStr.isBlank()) {
            newTest = testRepository.findById(Long.parseLong(newTestIdStr))
                    .filter(t -> t.getCourse().getId().equals(course.getId()))
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Test not found"));
        } else {
            // Default to next not-yet-passed test
            Test defaultTest = nextPageTest(reg.getUser(), course);
            if (defaultTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "No default test for " + reg.getUser().getUsername()
                                + ". Please choose a specific test.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
            newTest = defaultTest;
        }

        // Check for duplicate using JPQL (same user, same test, same date)
        Optional<TestRegistration> existing = testRegistrationRepository
                .findDuplicateByUserAndTest(reg.getUser().getId(), newTest.getId(), testDate.getId());
        if (existing.isPresent() && !existing.get().getId().equals(reg.getId())) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    reg.getUser().getUsername() + " is already registered for "
                            + newTest.getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Change the test (keeps all existing score, passed, attendance and note intact)
        reg.setTest(newTest);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                reg.getUser().getUsername() + " moved to " + newTest.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    // =========================================================================
    // Student detail page (read-only, whole-course history)
    // =========================================================================

    @GetMapping("/students/{userId}")
    public String studentDetail(@PathVariable String slug,
                                @PathVariable Long userId,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User currentUser = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(currentUser, course);
        requireInstructor(ctx);

        User student = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Participant not found"));

        // Verify participant and not staff
        Optional<CourseUser> cuOpt = courseUserRepository.findByUserAndCourse(student, course);
        if (cuOpt.isEmpty() || !cuOpt.get().isParticipant()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Participant not found");
        }
        if (student.isStaff()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Staff users have no detail page");
        }

        CourseUser cu = cuOpt.get();
        String pace = cu.getPace();

        // --- Aggregate statistics matching the run overview ---
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        long courseRunsCount = courseRunEnrollmentRepository.countNonDemoByUserAndCourseId(student, course.getId());

        // Unit progress
        List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(student, course.getId());
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        int unitsStarted = 0, unitsCompleted = 0;
        for (UnitProgress up : unitProgresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
            if (up.getStartedAt() != null) unitsStarted++;
            if (up.getFinishedAt() != null) unitsCompleted++;
        }

        // Tests registered, passed
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(student, course.getId());
        Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
        for (TestRegistration tr : registrations) {
            registrationByTestId.put(tr.getTest().getId(), tr);
        }
        int testsRegistered = registrations.size();
        int testsPassed = 0;
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        for (Test test : tests) {
            TestRegistration reg = registrationByTestId.get(test.getId());
            if (reg != null && testResultRepository.findByTestRegistration(reg)
                    .map(r -> Boolean.TRUE.equals(r.getPassed())).orElse(false)) {
                testsPassed++;
                break;
            }
        }

        // Total test failures
        int testFailures = (int) testResultRepository.countFailedSittingsByUserAndCourse(student, course.getId());

        // Open failures (failures of next test only)
        Test nextTestObj = null;
        for (Test test : tests) {
            TestRegistration reg = registrationByTestId.get(test.getId());
            boolean passedThis = reg != null && testResultRepository.findByTestRegistration(reg)
                    .map(r -> Boolean.TRUE.equals(r.getPassed())).orElse(false);
            if (!passedThis) {
                nextTestObj = test;
                break;
            }
        }

        Integer openFailures = null;
        if (nextTestObj != null) {
            long failuresOfNextTest = testResultRepository.countFailedSittingsByUserAndTest(student, nextTestObj.getId());
            openFailures = (int) failuresOfNextTest;
        }

        // Days since last attended
        Long daysSinceLastAttended = null;
        LocalDateTime mostRecentAttended = testResultRepository.findMostRecentAttendedTestDate(student, course.getId());
        if (mostRecentAttended != null) {
            LocalDate lastAttendedDate = mostRecentAttended.toLocalDate();
            LocalDate today = LocalDate.now(ProgressService.BERLIN);
            daysSinceLastAttended = java.time.temporal.ChronoUnit.DAYS.between(lastAttendedDate, today);
        }

        // Registered ahead
        LocalDateTime now = LocalDateTime.now();
        boolean registeredAhead = testResultRepository.hasFutureRegistration(student, course.getId(), now);

        // Next unit
        String nextUnitLabel = "—";
        for (Unit unit : units) {
            UnitProgress up = progressByUnitId.get(unit.getId());
            if (up == null || up.getFinishedAt() == null) {
                nextUnitLabel = unit.getTitle();
                break;
            }
        }

        // Pace label
        String paceLabel = switch (pace) {
            case "sprint" -> "Sprint";
            case "marathon" -> "Marathon";
            default -> "Normal";
        };

        // Overall status
        LocalDateTime nowBerlin = LocalDateTime.now(ProgressService.BERLIN);
        Map<Long, LocalDateTime> unitSchedule = progressService.buildUnitSchedule(course, pace, student);
        int unitsOverdue = 0;
        for (Unit unit : units) {
            ProgressService.UnitStatus status = progressService.calculateUnitStatus(
                    progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), nowBerlin);
            if (status == ProgressService.UnitStatus.OVERDUE || status == ProgressService.UnitStatus.BEHIND) {
                unitsOverdue++;
            }
        }

        Map<Long, LocalDateTime> testSchedule = progressService.buildTestSchedule(course, pace, student);
        int testsOverdue = 0;
        for (Test test : tests) {
            TestRegistration reg = registrationByTestId.get(test.getId());
            TestResult result = reg == null ? null : testResultRepository.findByTestRegistration(reg).orElse(null);
            ProgressService.TestStatus status = progressService.calculateTestStatus(
                    reg, result, testSchedule.get(test.getId()), nowBerlin);
            if (status == ProgressService.TestStatus.OVERDUE || status == ProgressService.TestStatus.FAILED) {
                testsOverdue++;
            }
        }

        ProgressService.ParticipantStatus overallStatus;
        if (unitsOverdue >= 4 || testsOverdue >= 2) {
            overallStatus = ProgressService.ParticipantStatus.RED;
        } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
            overallStatus = ProgressService.ParticipantStatus.YELLOW;
        } else {
            overallStatus = ProgressService.ParticipantStatus.GREEN;
        }

        // --- Course Runs this student is enrolled in ---
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByUserAndCourseId(student, course.getId());
        List<Map<String, Object>> runInfoList = new ArrayList<>();
        for (CourseRunEnrollment enrollment : enrollments) {
            CourseRun run = enrollment.getCourseRun();
            Map<String, Object> info = new LinkedHashMap<>();
            info.put("title", run.getTitle());
            info.put("startDate", run.getStartDate());
            info.put("endDate", run.getEndDate());
            info.put("status", run.getStatusLabel());
            info.put("sequence", enrollment.getSequence());
            runInfoList.add(info);
        }

        // --- Unit Progress (finished vs in-progress) ---
        List<Map<String, Object>> finishedUnits = new ArrayList<>();
        List<Map<String, Object>> inProgressUnits = new ArrayList<>();
        for (Unit unit : units) {
            UnitProgress up = progressByUnitId.get(unit.getId());
            if (up != null && up.getFinishedAt() != null) {
                Map<String, Object> umap = new LinkedHashMap<>();
                umap.put("runningNumber", unit.getRunningNumber());
                umap.put("title", unit.getTitle());
                umap.put("finishedAt", up.getFinishedAt().toLocalDate());
                finishedUnits.add(umap);
            } else if (up != null && up.getStartedAt() != null) {
                Map<String, Object> umap = new LinkedHashMap<>();
                umap.put("runningNumber", unit.getRunningNumber());
                umap.put("title", unit.getTitle());
                inProgressUnits.add(umap);
            }
        }

        // --- Test History (all registrations with results) ---
        List<Map<String, Object>> testHistory = new ArrayList<>();
        for (Test test : tests) {
            TestRegistration reg = registrationByTestId.get(test.getId());
            Map<String, Object> tmap = new LinkedHashMap<>();
            tmap.put("testTitle", test.getTitle());
            if (reg != null) {
                Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(reg);
                tmap.put("date", reg.getTestDate().getScheduledAt().toLocalDate());
                if (resultOpt.isPresent()) {
                    TestResult result = resultOpt.get();
                    tmap.put("attended", result.isAttended() ? "yes" : "no");
                    tmap.put("percentage", result.getPercentage() != null ? String.valueOf(result.getPercentage()) : "—");
                    tmap.put("passFail", Boolean.TRUE.equals(result.getPassed()) ? "passed" :
                            (Boolean.FALSE.equals(result.getPassed()) ? "failed" : "awaiting"));
                    tmap.put("notes", result.getNotes() != null ? result.getNotes() : "—");
                } else {
                    // Registered but no result yet
                    tmap.put("attended", "awaiting");
                    tmap.put("percentage", "—");
                    tmap.put("passFail", "awaiting");
                    tmap.put("notes", "—");
                }
            } else {
                // Not registered at all
                tmap.put("date", "—");
                tmap.put("attended", "—");
                tmap.put("percentage", "—");
                tmap.put("passFail", "awaiting");
                tmap.put("notes", "—");
            }
            testHistory.add(tmap);
        }

        model.addAttribute("course", course);
        model.addAttribute("ctx", ctx);
        model.addAttribute("student", student);
        model.addAttribute("pace", paceLabel);
        model.addAttribute("courseRunsCount", courseRunsCount);
        model.addAttribute("unitsStarted", unitsStarted);
        model.addAttribute("unitsCompleted", unitsCompleted);
        model.addAttribute("totalUnits", totalUnits);
        model.addAttribute("testsRegistered", testsRegistered);
        model.addAttribute("testsPassed", testsPassed);
        model.addAttribute("testFailures", testFailures);
        model.addAttribute("openFailures", openFailures);
        model.addAttribute("daysSinceLastAttended", daysSinceLastAttended);
        model.addAttribute("registeredAhead", registeredAhead);
        model.addAttribute("nextUnit", nextUnitLabel);
        model.addAttribute("overallStatus", overallStatus);
        model.addAttribute("runInfoList", runInfoList);
        model.addAttribute("finishedUnits", finishedUnits);
        model.addAttribute("inProgressUnits", inProgressUnits);
        model.addAttribute("testHistory", testHistory);
        return "courses/student_detail";
    }
}
