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
import java.util.stream.Collectors;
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
    private final CourseRunRepository courseRunRepository;
    private final CourseRunEnrollmentRepository courseRunEnrollmentRepository;
    private final TestDateRepository testDateRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
    private final TestRepository testRepository;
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
                                TestRepository testRepository,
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

    /** Returns active runs where the given user is the assigned instructor. */
    private List<CourseRun> getActiveRuns(Course course, User user) {
        return courseRunRepository.findByCourseWithInstructor(course).stream()
                .filter(r -> "active".equals(r.getStatus()))
                .filter(r -> r.getInstructor() != null && r.getInstructor().getId().equals(user.getId()))
                .sorted(Comparator.comparing(CourseRun::getTitle))
                .collect(Collectors.toList());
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

        List<CourseRun> activeRuns = getActiveRuns(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("participantCount", participantCount);
        model.addAttribute("pendingRequests", pendingRequests);
        model.addAttribute("runs", runs);
        model.addAttribute("activeRuns", activeRuns);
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
        List<CourseRun> activeRuns = getActiveRuns(course, user);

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
        model.addAttribute("activeRuns", activeRuns);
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
        List<CourseRun> activeRuns = getActiveRuns(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("requests", requests);
        model.addAttribute("activeRuns", activeRuns);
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
        List<CourseRun> activeRuns = getActiveRuns(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("participants", participants);
        model.addAttribute("activeRuns", activeRuns);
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
            // Use non-demo count for active/completed runs; demo runs show full count
            if ("demo".equals(run.getStatus())) {
                enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            } else {
                enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countNonDemoByCourseRun(run));
            }
            testDateCounts.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
            if (run.getInstructor() != null) {
                instructorNames.put(run.getId(), run.getInstructor().getUsername());
            }
        }

        List<CourseRun> activeRuns = getActiveRuns(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("instructorNames", instructorNames);
        model.addAttribute("statusFilter", statusFilter);
        model.addAttribute("scope", scope);
        model.addAttribute("activeRuns", activeRuns);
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
        List<CourseRun> activeRuns = getActiveRuns(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("form", formData(run));
        model.addAttribute("candidates", instructorCandidates(course, null));
        model.addAttribute("heading", "Create course run");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new/");
        model.addAttribute("activeRuns", activeRuns);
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
            List<CourseRun> activeRuns = getActiveRuns(course, user);

            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("form", formFromParams(params));
            model.addAttribute("candidates", instructorCandidates(course, null));
            model.addAttribute("heading", "Create course run");
            model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new/");
            model.addAttribute("activeRuns", activeRuns);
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

        List<CourseRun> activeRuns = getActiveRuns(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("form", formData(run));
        model.addAttribute("candidates", instructorCandidates(course, run.getInstructor()));
        model.addAttribute("heading", "Edit course run");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit/");
        model.addAttribute("activeRuns", activeRuns);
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
            List<CourseRun> activeRuns = getActiveRuns(course, user);

            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("form", formFromParams(params));
            model.addAttribute("candidates", instructorCandidates(course, run.getInstructor()));
            model.addAttribute("heading", "Edit course run");
            model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit/");
            model.addAttribute("activeRuns", activeRuns);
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
        List<CourseRun> activeRuns = getActiveRuns(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("units", units);
        model.addAttribute("testDates", testDates);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("activeRuns", activeRuns);
        model.addAttribute("currentUser", user);
        return "courses/course_run_schedule";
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
        List<CourseRun> activeRuns = getActiveRuns(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("testDates", testDates);
        model.addAttribute("registrationCounts", registrationCounts);
        model.addAttribute("activeRuns", activeRuns);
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
     * Find the participant's next not-yet-passed test: the lowest-numbered test
     * in the course for which they have no recorded passing result.
     * A passing result is one where attended=true and passed=true.
     */
    private Test findNextNotYetPassedTest(User user, Course course) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        for (Test test : tests) {
            boolean hasPassingResult = false;
            // Check all registrations for this user+test (across all test dates)
            List<TestRegistration> regsForTest = testRegistrationRepository
                    .findByUserAndCourseId(user, course.getId()).stream()
                    .filter(r -> r.getTest().getId().equals(test.getId()))
                    .toList();
            for (TestRegistration reg : regsForTest) {
                Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(reg);
                if (resultOpt.isPresent() && resultOpt.get().isAttended()
                        && Boolean.TRUE.equals(resultOpt.get().getPassed())) {
                    hasPassingResult = true;
                    break;
                }
            }
            if (!hasPassingResult) return test;
        }
        return null;  // All tests passed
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

        // All course tests (for dropdowns)
        List<Test> allTests = testRepository.findByCourseOrderByRunningNumber(course);

        // All participants of the course (for walk-in select — shows everyone; server rejects duplicates)
        List<CourseUser> allParticipants = courseUserRepository.findParticipantsByCourse(course);

        // Participant IDs already registered on this test date (to mark in dropdown & reject on add)
        Set<Long> registeredUserIds = registrations.stream()
                .map(r -> r.getUser().getId())
                .collect(java.util.stream.Collectors.toSet());

        // Next not-yet-passed test for each participant (for auto-default in add form)
        Map<Long, Test> nextNotPassedByUserId = new HashMap<>();
        for (CourseUser cu : allParticipants) {
            Test nextTest = findNextNotYetPassedTest(cu.getUser(), course);
            if (nextTest != null) {
                nextNotPassedByUserId.put(cu.getUser().getId(), nextTest);
            }
        }

        // Next not-yet-passed test for each registration's user (for change-test default)
        Map<Long, Test> nextNotPassedForReg = new HashMap<>();
        for (TestRegistration reg : registrations) {
            Test nextTest = findNextNotYetPassedTest(reg.getUser(), course);
            if (nextTest != null) {
                nextNotPassedForReg.put(reg.getId(), nextTest);
            }
        }

        List<CourseRun> activeRuns = getActiveRuns(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("allTests", allTests);
        model.addAttribute("allParticipants", allParticipants);
        model.addAttribute("registeredUserIds", registeredUserIds);
        model.addAttribute("nextNotPassedByUserId", nextNotPassedByUserId);
        model.addAttribute("nextNotPassedForReg", nextNotPassedForReg);
        model.addAttribute("activeRuns", activeRuns);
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
            String percentageStr = params.get(prefix + "percentage");
            String passedStr = params.get(prefix + "passed");
            String notesStr = params.get(prefix + "notes");

            boolean attendedChecked = "on".equals(attendedStr);  // only true when checkbox is checked
            boolean hasPercentage = percentageStr != null && !percentageStr.isBlank();
            boolean hasPassed = passedStr != null && !passedStr.isBlank();
            boolean notesChanged = notesStr != null;  // always present (form pre-populates)

            // Grade data: attended checked, score entered, or pass/fail selected
            boolean hasGradeInput = attendedChecked || hasPercentage || hasPassed;

            // Load existing result to determine whether anything changed and to preserve fields
            Optional<TestResult> existingOpt = testResultRepository.findByTestRegistration(reg);

            // Determine if we should process this row:
            // 1. Any grade input → save (even for new registrations)
            // 2. No grade input but notes differ from existing → update notes on existing result only
            // 3. Otherwise → skip (nothing changed)
            boolean notesDiffer = existingOpt.map(r -> {
                String existingNotes = r.getNotes();
                return !java.util.Objects.equals(existingNotes, notesStr);
            }).orElse(false);

            if (!hasGradeInput && !notesDiffer) continue;
            if (!hasGradeInput && existingOpt.isEmpty()) continue;  // notes-only on new reg → skip

            Double percentage = null;
            if (hasPercentage) {
                try {
                    percentage = Double.parseDouble(percentageStr.trim().replace(',', '.'));
                } catch (NumberFormatException ignored) {}
                if (percentage == null || percentage < 0 || percentage > 100) {
                    rejected.add(reg.getUser().getDisplayName() + " (\"" + percentageStr.trim() + "\")");
                    continue;
                }
            }

            // Load existing first to preserve untouched fields
            TestResult result = existingOpt.orElse(new TestResult());
            result.setTestRegistration(reg);
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);

            // Attended: only set when explicitly checked; otherwise leave as-is (existing or default)
            if (attendedChecked) {
                result.setAttended(true);
            }

            // Score: only set when provided
            if (hasPercentage) {
                result.setPercentage(percentage);
            }

            // Pass/fail: only set when explicitly chosen; empty means leave unchanged
            if (hasPassed) {
                result.setPassed("true".equals(passedStr) || "on".equals(passedStr));
            }

            // Notes: always update (form pre-populates current value, so empty = intentionally cleared)
            if (notesChanged) {
                result.setNotes(notesStr);
            }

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

    /** Add a walk-in participant for the current test date. */
    @PostMapping("/test-dates/{id}/add-participant")
    @Transactional
    public String addWalkIn(@PathVariable String slug,
                            @PathVariable Long id,
                            @RequestParam(value = "user_id", required = false) String userIdStr,
                            @RequestParam(value = "test_id", required = false) String testIdStr,
                            @AuthenticationPrincipal UserDetails principal,
                            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Validate user selection
        if (userIdStr == null || userIdStr.isBlank()) {
            redirectAttributes.addFlashAttribute("errorMessage", "Please select a participant.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }
        long userId;
        try {
            userId = Long.parseLong(userIdStr);
        } catch (NumberFormatException e) {
            redirectAttributes.addFlashAttribute("errorMessage", "Please select a participant.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        User targetUser = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Verify user is a participant of the course
        if (courseUserRepository.findByUserAndCourse(targetUser, course)
                .filter(CourseUser::isParticipant).isEmpty()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    targetUser.getUsername() + " is not a participant of this course.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Check: participant already has a registration on this test date?
        Optional<TestRegistration> existingOnDate = testRegistrationRepository
                .findByTestDateWithDetails(testDate).stream()
                .filter(r -> r.getUser().getId().equals(targetUser.getId()))
                .findFirst();
        if (existingOnDate.isPresent()) {
            TestRegistration existing = existingOnDate.get();
            redirectAttributes.addFlashAttribute("errorMessage",
                    targetUser.getUsername() + " is already registered for " + existing.getTest().getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Resolve the test: explicit selection, or auto (next not-yet-passed)
        Test chosenTest;
        if ("__auto__".equals(testIdStr) || testIdStr == null || testIdStr.isBlank()) {
            chosenTest = findNextNotYetPassedTest(targetUser, course);
            if (chosenTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        targetUser.getUsername() + " has passed all tests — please choose a test explicitly.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
        } else {
            chosenTest = testRepository.findById(Long.parseLong(testIdStr))
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        }

        // Create the registration (no TestResult — empty grade row)
        TestRegistration reg = new TestRegistration();
        reg.setUser(targetUser);
        reg.setTest(chosenTest);
        reg.setTestDate(testDate);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                targetUser.getUsername() + " registered for " + chosenTest.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    /** Change a registration's test (stays on same test date). */
    @PostMapping("/test-dates/{id}/change-test")
    @Transactional
    public String changeTest(@PathVariable String slug,
                             @PathVariable Long id,
                             @RequestParam("registration_id") Long registrationId,
                             @RequestParam(value = "test_id", required = false) String testIdStr,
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
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Resolve the test: explicit selection, or auto (next not-yet-passed)
        Test chosenTest;
        if ("__auto__".equals(testIdStr)) {
            chosenTest = findNextNotYetPassedTest(reg.getUser(), course);
            if (chosenTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        reg.getUser().getUsername() + " has passed all tests — please choose a test explicitly.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
        } else {
            chosenTest = testRepository.findById(Long.parseLong(testIdStr))
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        }

        // Check for duplicate (user already registered for this test on this date)
        Optional<TestRegistration> existing = testRegistrationRepository
                .findByUserAndTestAndTestDate(reg.getUser(), chosenTest, testDate);
        if (existing.isPresent() && !existing.get().getId().equals(reg.getId())) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    reg.getUser().getUsername() + " is already registered for " + chosenTest.getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // If same test, nothing to do
        if (chosenTest.getId().equals(reg.getTest().getId())) {
            redirectAttributes.addFlashAttribute("successMessage",
                    reg.getUser().getUsername() + " is already registered for " + chosenTest.getTitle() + ".");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        String oldTitle = reg.getTest().getTitle();
        reg.setTest(chosenTest);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                reg.getUser().getUsername() + ": moved from " + oldTitle + " to " + chosenTest.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    // =========================================================================
    // Run overview
    // =========================================================================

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

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Get enrolled participants, excluding demo enrollments and staff (Requirement 6)
        List<CourseRunEnrollment> nonDemoEnrollments = courseRunEnrollmentRepository.findNonDemoByCourseRunWithUser(run);
        List<CourseUser> participants = new ArrayList<>();
        for (CourseRunEnrollment cre : nonDemoEnrollments) {
            // Skip staff users
            if (cre.getUser().isStaff()) continue;
            courseUserRepository.findWithUserByUserAndCourse(cre.getUser(), course)
                    .ifPresent(participants::add);
        }

        // Sort by last name, first name to match the overview pattern
        participants.sort(Comparator.comparing((CourseUser cu) -> cu.getUser().getLastName() != null ? cu.getUser().getLastName() : "")
                .thenComparing(cu -> cu.getUser().getFirstName() != null ? cu.getUser().getFirstName() : ""));

        List<ProgressService.RunParticipantOverviewRow> rows = progressService.getRunOverview(course, run, participants);
        List<CourseRun> activeRuns = getActiveRuns(course, user);

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"run_overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Course runs,Email,Pace,Units Started,Units Completed,Total Units,Tests Registered,Tests Completed,Failed,Next Unit,Next Test,Status");
            for (ProgressService.RunParticipantOverviewRow row : rows) {
                writer.printf("%s,%d,%s,%s,%d,%d,%d,%d,%d,%d,%s,%s,%s%n",
                        row.user().getDisplayName(), row.courseRuns(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.testsRegistered(), row.testsCompleted(), row.testsFailed(),
                        row.nextUnit(), row.nextTest(), row.status().label());
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("rows", rows);
        model.addAttribute("activeRuns", activeRuns);
        model.addAttribute("currentUser", user);
        return "courses/run_overview";
    }

    // =========================================================================
    // Run enrollments
    // =========================================================================

    @GetMapping("/courseruns/{id}/enrollments")
    public String courseRunEnrollments(@PathVariable String slug,
                                       @PathVariable Long id,
                                       @AuthenticationPrincipal UserDetails principal,
                                       Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        // Non-instructors can view the roster but not change enrollments
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
        }

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        // Sort by username for consistent display
        enrollments.sort(Comparator.comparing(e -> e.getUser().getUsername()));

        // Participants not yet enrolled in this run (for the select)
        List<CourseUser> availableParticipants = courseUserRepository.findParticipantsNotInRun(course, id);
        availableParticipants.sort(Comparator.comparing(cu -> cu.getUser().getUsername()));

        // All course runs for move-destination options (Requirement 4)
        List<CourseRun> allRuns = courseRunRepository.findByCourseOrderByStartDate(course);
        allRuns.sort(Comparator.comparing(CourseRun::getTitle));

        // Build per-user map: candidate runs (those not enrolled in, excluding current run)
        Map<Long, List<CourseRun>> candidateRunsByUserId = new HashMap<>();
        for (CourseRunEnrollment e : enrollments) {
            List<CourseRunEnrollment> userEnrollments =
                    courseRunEnrollmentRepository.findByUserAndCourseIdWithRuns(e.getUser(), course.getId());
            Set<Long> enrolledIds = userEnrollments.stream()
                    .map(enr -> enr.getCourseRun().getId())
                    .collect(java.util.stream.Collectors.toSet());

            List<CourseRun> candidates = allRuns.stream()
                    .filter(cr -> !enrolledIds.contains(cr.getId()))
                    .toList();
            candidateRunsByUserId.put(e.getUser().getId(), candidates);
        }

        List<CourseRun> activeRuns = getActiveRuns(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("availableParticipants", availableParticipants);
        model.addAttribute("candidateRunsByUserId", candidateRunsByUserId);
        model.addAttribute("activeRuns", activeRuns);
        model.addAttribute("currentUser", user);
        return "courses/run_enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments")
    @Transactional
    public String enrollParticipantInRun(@PathVariable String slug,
                                         @PathVariable Long id,
                                         @RequestParam("course_user_id") Long courseUserId,
                                         @AuthenticationPrincipal UserDetails principal,
                                         RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Only instructors can change enrollments.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseUser cu = courseUserRepository.findById(courseUserId)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Check not already enrolled
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(cu.getUser(), run).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    cu.getUser().getUsername() + " is already enrolled in " + run.getTitle() + ".");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        // Determine next sequence number
        long maxSeq = courseRunEnrollmentRepository.findByCourseRun(run).stream()
                .mapToLong(CourseRunEnrollment::getSequence).max().orElse(0);

        CourseRunEnrollment cre = new CourseRunEnrollment();
        cre.setUser(cu.getUser());
        cre.setCourseRun(run);
        cre.setSequence((int) maxSeq + 1);
        courseRunEnrollmentRepository.save(cre);

        redirectAttributes.addFlashAttribute("successMessage",
                "Enrolled " + cu.getUser().getUsername() + " in " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    @PostMapping("/courseruns/{runId}/enrollments/{userId}/remove")
    @Transactional
    public String removeParticipantFromRun(@PathVariable String slug,
                                           @PathVariable Long runId,
                                           @PathVariable Long userId,
                                           @AuthenticationPrincipal UserDetails principal,
                                           RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Only instructors can change enrollments.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/enrollments/";
        }

        CourseRun run = courseRunRepository.findWithCourseById(runId)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        de.pacer.domain.User targetUser = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRunEnrollment cre = courseRunEnrollmentRepository.findByUserAndCourseRun(targetUser, run)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        String username = targetUser.getUsername();
        courseRunEnrollmentRepository.delete(cre);

        redirectAttributes.addFlashAttribute("successMessage",
                "Removed " + username + " from " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/enrollments/";
    }

    @PostMapping("/courseruns/{runId}/enrollments/{userId}/move")
    @Transactional
    public String moveParticipantToRun(@PathVariable String slug,
                                       @PathVariable Long runId,
                                       @PathVariable Long userId,
                                       @RequestParam("target_run_id") Long targetRunId,
                                       @AuthenticationPrincipal UserDetails principal,
                                       RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Only instructors can change enrollments.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/enrollments/";
        }

        CourseRun sourceRun = courseRunRepository.findWithCourseById(runId)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRun targetRun = courseRunRepository.findWithCourseById(targetRunId)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        de.pacer.domain.User targetUser = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Validate: user must be enrolled in source run
        CourseRunEnrollment sourceEnrollment = courseRunEnrollmentRepository.findByUserAndCourseRun(targetUser, sourceRun)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Validate: user must NOT already be enrolled in target run (Requirement 4)
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(targetUser, targetRun).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    targetUser.getUsername() + " is already enrolled in " + targetRun.getTitle() + ".");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/enrollments/";
        }

        // Remove from source run
        String username = targetUser.getUsername();
        courseRunEnrollmentRepository.delete(sourceEnrollment);

        // Enroll in target run (determine next sequence number)
        long maxSeq = courseRunEnrollmentRepository.findByCourseRun(targetRun).stream()
                .mapToLong(CourseRunEnrollment::getSequence).max().orElse(0);

        CourseRunEnrollment newEnrollment = new CourseRunEnrollment();
        newEnrollment.setUser(targetUser);
        newEnrollment.setCourseRun(targetRun);
        newEnrollment.setSequence((int) maxSeq + 1);
        courseRunEnrollmentRepository.save(newEnrollment);

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + username + " to " + targetRun.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/enrollments/";
    }
}
