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
    private final LearningGoalRepository learningGoalRepository;
    private final LearningGoalProgressRepository learningGoalProgressRepository;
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
                                UnitProgressRepository unitProgressRepository,
                                LearningGoalRepository learningGoalRepository,
                                LearningGoalProgressRepository learningGoalProgressRepository,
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
        this.unitProgressRepository = unitProgressRepository;
        this.learningGoalRepository = learningGoalRepository;
        this.learningGoalProgressRepository = learningGoalProgressRepository;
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
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed,Failed");
            for (ProgressService.ParticipantOverviewRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%d%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed(), row.testsFailed());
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
            // Use countActiveNonStaffByCourseRun to exclude staff and demo enrollments from the count
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countActiveNonStaffByCourseRun(run));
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
        // Filter out staff users and demo-run enrollments
        if (run.getStatus() != null && "demo".equals(run.getStatus())) {
            return new ArrayList<>();
        }

        List<CourseUser> participants = new ArrayList<>();
        for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByCourseRunWithUser(run)) {
            User u = e.getUser();
            // Exclude staff users from overview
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
        List<CourseUser> participants = runParticipants(run, course);
        List<ProgressService.CourseRunParticipantRow> rows = progressService.getCourseRunOverview(course, participants);
        List<ProgressService.NextTestSummaryRow> summary = progressService.getNextTestSummary(course, rows);

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed,Test Failures,Open Failures");
            for (ProgressService.CourseRunParticipantRow row : rows) {
                String openFail = row.openFailures() != null ? String.valueOf(row.openFailures()) : "—";
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%d,%s%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed(),
                        row.totalTestFailures(), openFail);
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

        CourseRun run = resolveRun(id, course);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment e : enrollments) enrolledUserIds.add(e.getUser().getId());

        List<CourseUser> available = new ArrayList<>();
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
            if (!enrolledUserIds.contains(cu.getUser().getId())) available.add(cu);
        }

        // Get all other runs for this course (candidates for moving)
        List<CourseRun> allRuns = courseRunRepository.findByCourseOrderByStartDate(course);

        // Build map of enrollmentId -> candidate target runs for each current enrollment
        // Candidates exclude: the source run itself and all runs the user is already enrolled in
        Map<Long, List<CourseRun>> enrollmentCandidates = new HashMap<>();
        for (CourseRunEnrollment enr : enrollments) {
            User participant = enr.getUser();
            Set<Long> participantRunIds = new HashSet<>();
            for (CourseRun run2 : allRuns) {
                if (courseRunEnrollmentRepository.findByUserAndCourseRun(participant, run2).isPresent()) {
                    participantRunIds.add(run2.getId());
                }
            }
            List<CourseRun> candidates = new ArrayList<>();
            for (CourseRun possibleTarget : allRuns) {
                // Exclude source run and runs user is already in
                if (!possibleTarget.getId().equals(run.getId()) && !participantRunIds.contains(possibleTarget.getId())) {
                    candidates.add(possibleTarget);
                }
            }
            enrollmentCandidates.put(enr.getId(), candidates);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("available", available);
        model.addAttribute("enrollmentCandidates", enrollmentCandidates);
        model.addAttribute("currentUser", user);
        // Pass explicitly whether the viewer can modify enrollments
        model.addAttribute("canEditEnrollments", ctx.canInstruct());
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
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", "Only instructors can change enrollments.");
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
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", "Only instructors can change enrollments.");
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

    /** Move a participant from the current run to another run. */
    @PostMapping("/courseruns/{id}/enrollments/{enrollmentId}/move")
    @Transactional
    public String moveToAnotherRun(@PathVariable String slug,
                                   @PathVariable Long id,
                                   @PathVariable Long enrollmentId,
                                   @RequestParam("target_run_id") Long targetRunId,
                                   @AuthenticationPrincipal UserDetails principal,
                                   RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", "Only instructors can change enrollments.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun sourceRun = resolveRun(id, course);
        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(sourceRun.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Resolve target run - ensure it belongs to the same course
        CourseRun targetRun = courseRunRepository.findWithCourseById(targetRunId)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User participant = enrollment.getUser();
        String title = targetRun.getTitle();

        // Check not already enrolled in target run
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(participant, targetRun).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already enrolled in that run.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        // Delete from source run and add to target run
        courseRunEnrollmentRepository.delete(enrollment);

        long count = courseRunEnrollmentRepository.countByCourseRun(targetRun);
        CourseRunEnrollment newEnrollment = new CourseRunEnrollment();
        newEnrollment.setUser(participant);
        newEnrollment.setCourseRun(targetRun);
        newEnrollment.setSequence((int) count + 1);
        courseRunEnrollmentRepository.save(newEnrollment);

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + participant.getUsername() + " to " + title + ".");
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

        // All tests in the course (for add walk-in and change-test dropdowns)
        List<Test> courseTests = testRepository.findByCourseOrderByRunningNumber(course);

        // All participants of the course (for add walk-in)
        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);

        // Build a set of user IDs already registered for this test date
        Set<Long> registeredUserIds = new HashSet<>();
        for (TestRegistration reg : registrations) {
            registeredUserIds.add(reg.getUser().getId());
        }

        // For each participant, compute their next not-yet-passed test
        List<Long> passedTestIds = testResultRepository.findPassedTestIdsByUserAndCourse(user, course.getId());
        Map<Long, Test> nextNotYetPassedByParticipantId = computeNextNotYetPassedTests(course, participants, courseTests);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("courseTests", courseTests);
        model.addAttribute("participants", participants);
        model.addAttribute("registeredUserIds", registeredUserIds);
        model.addAttribute("nextNotYetPassedByParticipantId", nextNotYetPassedByParticipantId);
        // Also provide simple Map<Long, Long> of participantId -> testId for JavaScript use
        Map<Long, Long> nextTestIdMap = new HashMap<>();
        for (Map.Entry<Long, Test> e : nextNotYetPassedByParticipantId.entrySet()) {
            if (e.getValue() != null) {
                nextTestIdMap.put(e.getKey(), e.getValue().getId());
            }
        }
        model.addAttribute("nextTestIdByParticipantId", nextTestIdMap);
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    /**
     * For each participant, find their "next not-yet-passed test" — the lowest-numbered
     * test in the course for which they have no recorded passing result.
     */
    private Map<Long, Test> computeNextNotYetPassedTests(Course course, List<CourseUser> participants,
                                                          List<Test> courseTests) {
        Map<Long, Test> result = new HashMap<>();
        
        // Build a map: participantId -> set of test IDs they have passed
        Map<Long, Set<Long>> passedByParticipant = new HashMap<>();
        for (CourseUser cu : participants) {
            List<Long> passedIds = testResultRepository.findPassedTestIdsByUserAndCourse(cu.getUser(), course.getId());
            passedByParticipant.put(cu.getUser().getId(), new HashSet<>(passedIds));
        }

        // For each participant, find the first test they haven't passed
        for (CourseUser cu : participants) {
            Set<Long> passed = passedByParticipant.getOrDefault(cu.getUser().getId(), Collections.emptySet());
            Test next = null;
            for (Test t : courseTests) {
                if (!passed.contains(t.getId())) {
                    next = t;
                    break;
                }
            }
            // If 'next' is null, it means they've passed all tests — no default
            result.put(cu.getUser().getId(), next);
        }

        return result;
    }

    // =========================================================================
    // Add walk-in participant
    // =========================================================================

    @PostMapping("/test-dates/{id}/results/add-participant")
    @Transactional
    public String addWalkIn(@PathVariable String slug,
                            @PathVariable Long id,
                            @RequestParam("participant_id") Long participantId,
                            @RequestParam(required = false) String testIdParam,
                            @AuthenticationPrincipal UserDetails principal,
                            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User participant = userRepository.findById(participantId).orElse(null);
        if (participant == null) {
            redirectAttributes.addFlashAttribute("errorMessage", "Participant not found.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Determine which test to register for
        Test targetTest;
        if (testIdParam != null && !testIdParam.isBlank()) {
            targetTest = testRepository.findById(Long.parseLong(testIdParam)).orElse(null);
            if (targetTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage", "Test not found.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
        } else {
            // Use next not-yet-passed test as default
            List<Long> passedIds = testResultRepository.findPassedTestIdsByUserAndCourse(participant, course.getId());
            List<Test> courseTests = testRepository.findByCourseOrderByRunningNumber(course);
            Set<Long> passedSet = new HashSet<>(passedIds);
            targetTest = null;
            for (Test t : courseTests) {
                if (!passedSet.contains(t.getId())) {
                    targetTest = t;
                    break;
                }
            }
            if (targetTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "No test selected — participant has passed all tests in this course.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
        }

        // Check for duplicate registration
        if (testRegistrationRepository.existsByUserAndTestAndTestDate(participant, targetTest, testDate)) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already registered for " + targetTest.getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Create the registration
        TestRegistration reg = new TestRegistration();
        reg.setUser(participant);
        reg.setTest(targetTest);
        reg.setTestDate(testDate);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                participant.getUsername() + " registered for " + targetTest.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    // =========================================================================
    // Change registration test
    // =========================================================================

    @PostMapping("/test-dates/{id}/results/change-test")
    @Transactional
    public String changeTest(@PathVariable String slug,
                             @PathVariable Long id,
                             @RequestParam("registration_id") Long registrationId,
                             @RequestParam(required = false) String newTestIdParam,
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

        // Verify this registration belongs to this test date
        if (!reg.getTestDate().getId().equals(testDate.getId())) {
            redirectAttributes.addFlashAttribute("errorMessage", "Registration not found for this test date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Determine which test to change to
        Test targetTest;
        if (newTestIdParam != null && !newTestIdParam.isBlank()) {
            Long newTestId = Long.parseLong(newTestIdParam);
            targetTest = testRepository.findById(newTestId).orElse(null);
            if (targetTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage", "Test not found.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
        } else {
            // Use next not-yet-passed test as default
            User participant = reg.getUser();
            List<Long> passedIds = testResultRepository.findPassedTestIdsByUserAndCourse(participant, course.getId());
            List<Test> courseTests = testRepository.findByCourseOrderByRunningNumber(course);
            Set<Long> passedSet = new HashSet<>(passedIds);
            targetTest = null;
            for (Test t : courseTests) {
                if (!passedSet.contains(t.getId())) {
                    targetTest = t;
                    break;
                }
            }
            if (targetTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "No test selected — participant has passed all tests in this course.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
        }

        // Check for duplicate registration (changing to same test is a no-op, not an error)
        if (!reg.getTest().getId().equals(targetTest.getId())) {
            if (testRegistrationRepository.existsByUserAndTestAndTestDate(reg.getUser(), targetTest, testDate)) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        reg.getUser().getUsername() + " is already registered for " + targetTest.getTitle() + " on this date.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
        }

        // Change the test
        reg.setTest(targetTest);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                reg.getUser().getUsername() + "'s registration moved to " + targetTest.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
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

            // Get existing result to determine if anything actually changed
            TestResult existingResult = testResultRepository.findByTestRegistration(reg).orElse(null);

            // Check if there are any meaningful changes to save
            boolean hasAttendedChange = attendedStr != null && 
                    !(existingResult != null && existingResult.isAttended());
            boolean hasPercentageInput = percentageStr != null && !percentageStr.isBlank();
            boolean hasPassedInput = passedStr != null && 
                    !"Unset".equals(passedStr) && !passedStr.isEmpty();
            String notesTrimmed = notesStr != null ? notesStr.trim() : null;
            boolean hasNotesChange = isNotesChanged(existingResult, notesTrimmed);

            // If nothing meaningful changed, skip saving
            if (!hasAttendedChange && !hasPercentageInput && !hasPassedInput && !hasNotesChange) {
                continue;
            }

            // Validate percentage if provided and non-empty
            Double percentage = null;
            boolean setPercentage = false;
            if (hasPercentageInput) {
                try {
                    percentage = Double.parseDouble(percentageStr.trim().replace(',', '.'));
                } catch (NumberFormatException ignored) {}
                if (percentage == null || percentage < 0 || percentage > 100) {
                    rejected.add(reg.getUser().getDisplayName() + " (\"" + percentageStr.trim() + "\")");
                    continue;
                }
                setPercentage = true;
            }

            TestResult result = existingResult != null ? existingResult : new TestResult();
            result.setTestRegistration(reg);
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);

            // Set attended only when checkbox is explicitly checked (sent). 
            // Not checking it leaves existing state unchanged.
            if (hasAttendedChange) {
                result.setAttended(true);
            }

            // Set percentage only if explicitly provided and valid
            if (setPercentage) {
                result.setPercentage(percentage);
            }

            // Set passed only if explicitly selected (not unset/empty). 
            // "true" → passed, any other non-empty value treated as per spec.
            // If empty string "", leave pass/fail untouched.
            if (hasPassedInput) {
                if ("true".equals(passedStr)) {
                    result.setPassed(true);
                } else if ("false".equals(passedStr)) {
                    result.setPassed(false);
                }
                // If neither true nor false explicitly, leave unchanged
            }

            // Notes — sync if changed (converting empty string to null)
            if (hasNotesChange) {
                result.setNotes(notesTrimmed.isEmpty() ? null : notesTrimmed);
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

    /** Check if notes have changed from existing value. */
    private boolean isNotesChanged(TestResult existing, String newNotes) {
        if (existing == null) {
            // New result - any input counts as a change
            return newNotes != null;
        }
        String existingNotes = existing.getNotes();
        boolean existingEmpty = existingNotes == null || existingNotes.isBlank();
        boolean newEmpty = newNotes == null || newNotes.isEmpty();
        if (existingEmpty && newEmpty) return false;
        return !existingNotes.equals(newNotes);
    }

    // =========================================================================
    // Student detail page
    // =========================================================================

    /**
     * Data for a finished unit in the student detail page.
     */
    private record FinishedUnit(Long id, Integer runningNumber, String title, LocalDateTime finishedAt) {}

    /**
     * Data for an in-progress unit in the student detail page.
     */
    private record InProgressUnit(Long id, Integer runningNumber, String title) {}

    /**
     * Full data for a test sitting (registration + optional result).
     */
    private record TestSitting(
            Long registrationId,
            Integer testRunningNumber,
            String testTitle,
            LocalDate testDate,
            Boolean attended,
            Double percentage,
            Boolean passed,
            String notes,
            boolean awaitingResult
    ) {}

    @GetMapping("/student/{userId}")
    public String studentDetail(@PathVariable String slug,
                                @PathVariable Long userId,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User currentUser = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(currentUser, course);
        requireInstructor(ctx);

        // Resolve the target student
        User student = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Student not found"));

        // Verify student is a participant of this course
        CourseUser cu = courseUserRepository.findByUserAndCourse(student, course)
                .orElse(null);
        if (cu == null || !cu.isParticipant()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Student not found in this course");
        }

        String pace = cu.getPace();

        // --- Course runs the student is enrolled in ---
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByUserAndCourseId(student, course.getId());
        List<StudentRunInfo> runInfoList = new ArrayList<>();
        for (CourseRunEnrollment enr : enrollments) {
            CourseRun run = enr.getCourseRun();
            // Skip demo runs from the display
            if ("demo".equalsIgnoreCase(run.getStatus())) continue;
            runInfoList.add(new StudentRunInfo(
                    run.getTitle(),
                    run.getStartDate(),
                    run.getEndDate(),
                    run.getStatus(),
                    enr.getSequence()
            ));
        }

        // --- Unit progress ---
        List<UnitProgress> allUnitProgresses = unitProgressRepository.findByUserAndCourseId(student, course.getId());
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        for (UnitProgress up : allUnitProgresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
        }

        List<de.pacer.domain.Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<FinishedUnit> finishedUnits = new ArrayList<>();
        List<InProgressUnit> inProgressUnits = new ArrayList<>();

        for (de.pacer.domain.Unit unit : units) {
            UnitProgress up = progressByUnitId.get(unit.getId());
            if (up != null && up.getFinishedAt() != null) {
                finishedUnits.add(new FinishedUnit(
                        unit.getId(),
                        unit.getRunningNumber(),
                        unit.getTitle(),
                        up.getFinishedAt()
                ));
            } else if (up != null && up.getStartedAt() != null) {
                inProgressUnits.add(new InProgressUnit(
                        unit.getId(),
                        unit.getRunningNumber(),
                        unit.getTitle()
                ));
            }
        }

        // --- Statistics (same as CourseRunParticipantRow calculations) ---
        int courseRunsCount = runInfoList.size();
        int totalUnits = units.size();
        int unitsStarted = 0, unitsCompleted = finishedUnits.size();
        for (UnitProgress up : allUnitProgresses) {
            if (up.getStartedAt() != null) unitsStarted++;
        }

        // Goals
        int totalGoals = 0;
        for (de.pacer.domain.Unit unit : units) {
            totalGoals += learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
        }
        int goalsAchieved = learningGoalProgressRepository.findByUserAndCourseId(student, course.getId()).size();

        // Tests
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(student, course.getId());
        Set<Long> distinctTestIdsRegistered = new HashSet<>();
        Set<Long> testIdsPassed = new HashSet<>();
        for (TestRegistration tr : registrations) {
            distinctTestIdsRegistered.add(tr.getTest().getId());
        }
        for (TestRegistration tr : registrations) {
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
            if (resultOpt.isPresent()) {
                TestResult r = resultOpt.get();
                if (r.isAttended() && Boolean.TRUE.equals(r.getPassed())) {
                    testIdsPassed.add(tr.getTest().getId());
                }
            }
        }
        int testsRegistered = distinctTestIdsRegistered.size();
        int testsPassed = testIdsPassed.size();

        // Total test failures
        int totalTestFailures = countTotalTestFailuresLocal(student, course.getId());

        // Next test
        List<de.pacer.domain.Test> courseTests = testRepository.findByCourseOrderByRunningNumber(course);
        de.pacer.domain.Test nextTestObj = null;
        for (de.pacer.domain.Test test : courseTests) {
            if (!hasTestPassResultLocal(student, test)) {
                nextTestObj = test;
                break;
            }
        }

        // Open failures
        Integer openFailures = null;
        if (nextTestObj != null) {
            openFailures = countFailedSittingsOfTestLocal(student, nextTestObj);
        }

        // Days since last attended
        Integer daysSinceLastAttended = null;
        LocalDate lastAttendedDate = getLastAttendedDateLocal(student, course.getId());
        if (lastAttendedDate != null) {
            daysSinceLastAttended = (int) java.time.temporal.ChronoUnit.DAYS.between(lastAttendedDate, LocalDate.now());
        }

        // Registered ahead
        boolean registeredAhead = hasFutureRegistrationLocal(student, course.getId());

        // Overall status
        LocalDateTime now = LocalDateTime.now();
        Map<Long, LocalDateTime> unitSchedule = progressService.buildUnitSchedule(course, pace, student);
        int unitsOverdue = 0;
        for (de.pacer.domain.Unit unit : units) {
            ProgressService.UnitStatus status = progressService.calculateUnitStatus(
                    progressByUnitId.get(unit.getId()),
                    unitSchedule.get(unit.getId()),
                    now
            );
            if (status == ProgressService.UnitStatus.OVERDUE || status == ProgressService.UnitStatus.BEHIND) {
                unitsOverdue++;
            }
        }

        Map<Long, LocalDateTime> testSchedule = progressService.buildTestSchedule(course, pace, student);
        int testsOverdue = 0;
        for (de.pacer.domain.Test test : courseTests) {
            TestStatusResultLocal best = 
                    getBestTestStatusLocal(student, test.getId());
            ProgressService.TestStatus status = progressService.calculateTestStatus(
                    best.reg(), best.result(), testSchedule.get(test.getId()), now
            );
            if (status == ProgressService.TestStatus.OVERDUE || status == ProgressService.TestStatus.FAILED) {
                testsOverdue++;
            }
        }

        ProgressService.ParticipantStatus overall;
        if (unitsOverdue >= 4 || testsOverdue >= 2) {
            overall = ProgressService.ParticipantStatus.RED;
        } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
            overall = ProgressService.ParticipantStatus.YELLOW;
        } else {
            overall = ProgressService.ParticipantStatus.GREEN;
        }

        // --- Test history (all registrations with results) ---
        List<TestSitting> testHistory = new ArrayList<>();
        for (TestRegistration tr : registrations) {
            de.pacer.domain.Test test = tr.getTest();
            LocalDate scheduledDate = tr.getTestDate().getScheduledAt().toLocalDate();
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
            if (resultOpt.isPresent()) {
                TestResult result = resultOpt.get();
                testHistory.add(new TestSitting(
                        tr.getId(),
                        test.getRunningNumber(),
                        test.getTitle(),
                        scheduledDate,
                        result.isAttended() ? true : false,
                        result.getPercentage(),
                        result.getPassed(),
                        result.getNotes(),
                        false
                ));
            } else {
                testHistory.add(new TestSitting(
                        tr.getId(),
                        test.getRunningNumber(),
                        test.getTitle(),
                        scheduledDate,
                        null,
                        null,
                        null,
                        null,
                        true
                ));
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("student", student);
        model.addAttribute("pace", pace);
        
        // Statistics
        model.addAttribute("statisticsCourseRuns", courseRunsCount);
        model.addAttribute("statisticsUnitsStarted", unitsStarted);
        model.addAttribute("statisticsUnitsCompleted", unitsCompleted);
        model.addAttribute("statisticsTotalUnits", totalUnits);
        model.addAttribute("statisticsGoalsAchieved", goalsAchieved);
        model.addAttribute("statisticsTotalGoals", totalGoals);
        model.addAttribute("statisticsTestsRegistered", testsRegistered);
        model.addAttribute("statisticsTestsPassed", testsPassed);
        model.addAttribute("statisticsTestFailures", totalTestFailures);
        model.addAttribute("statisticsOpenFailures", openFailures);
        model.addAttribute("statisticsDaysSinceLastAttended", daysSinceLastAttended);
        model.addAttribute("statisticsRegisteredAhead", registeredAhead);
        model.addAttribute("statisticsNextTest", nextTestObj != null ? nextTestObj.getTitle() : null);
        model.addAttribute("statisticsPace", pace);
        model.addAttribute("statisticsOverallStatus", overall);

        // Course runs
        model.addAttribute("courseRunsList", runInfoList);

        // Unit progress
        model.addAttribute("finishedUnits", finishedUnits);
        model.addAttribute("inProgressUnits", inProgressUnits);

        // Test history
        model.addAttribute("testHistory", testHistory);

        model.addAttribute("currentUser", currentUser);
        return "courses/instructor_student_detail";
    }

    /** Helper record for course run info on student detail. */
    private record StudentRunInfo(String title, LocalDate startDate, LocalDate endDate, String status, int sequence) {}

    /** Local version of countTotalTestFailures - counts all attended-and-fail results across all registrations. */
    private int countTotalTestFailuresLocal(User user, Long courseId) {
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, courseId);
        int failures = 0;
        for (TestRegistration tr : registrations) {
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
            if (resultOpt.isPresent()) {
                TestResult r = resultOpt.get();
                if (r.isAttended() && Boolean.FALSE.equals(r.getPassed())) {
                    failures++;
                }
            }
        }
        return failures;
    }

    /** Local hasTestPassResult. */
    private boolean hasTestPassResultLocal(User user, de.pacer.domain.Test test) {
        List<TestRegistration> regs = testRegistrationRepository.findByUserAndTestId(user, test.getId());
        for (TestRegistration reg : regs) {
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(reg);
            if (resultOpt.map(r -> r.isAttended() && Boolean.TRUE.equals(r.getPassed())).orElse(false)) {
                return true;
            }
        }
        return false;
    }

    /** Local count of failed sittings for a specific test. */
    private int countFailedSittingsOfTestLocal(User user, de.pacer.domain.Test test) {
        List<TestRegistration> regs = testRegistrationRepository.findByUserAndTestId(user, test.getId());
        int failures = 0;
        for (TestRegistration reg : regs) {
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(reg);
            if (resultOpt.isPresent()) {
                TestResult r = resultOpt.get();
                if (r.isAttended() && Boolean.FALSE.equals(r.getPassed())) {
                    failures++;
                }
            }
        }
        return failures;
    }

    /** Local get last attended date. */
    private LocalDate getLastAttendedDateLocal(User user, Long courseId) {
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, courseId);
        LocalDate lastDate = null;
        for (TestRegistration tr : registrations) {
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
            if (resultOpt.isPresent()) {
                TestResult r = resultOpt.get();
                if (r.isAttended()) {
                    LocalDate testDate = tr.getTestDate().getScheduledAt().toLocalDate();
                    if (lastDate == null || testDate.isAfter(lastDate)) {
                        lastDate = testDate;
                    }
                }
            }
        }
        return lastDate;
    }

    /** Local has future registration. */
    private boolean hasFutureRegistrationLocal(User user, Long courseId) {
        LocalDateTime now = LocalDateTime.now();
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, courseId);
        for (TestRegistration tr : registrations) {
            if (tr.getTestDate().getScheduledAt().isAfter(now)) {
                return true;
            }
        }
        return false;
    }

    /** Local get best test status. */
    private record TestStatusResultLocal(TestRegistration reg, TestResult result) {}

    private TestStatusResultLocal getBestTestStatusLocal(User user, Long testId) {
        List<TestRegistration> regs = testRegistrationRepository.findByUserAndTestId(user, testId);
        
        TestRegistration bestReg = null;
        TestResult bestResult = null;
        
        for (TestRegistration reg : regs) {
            Optional<TestResult> resOpt = testResultRepository.findByTestRegistration(reg);
            if (resOpt.map(r -> Boolean.TRUE.equals(r.getPassed())).orElse(false)) {
                bestReg = reg;
                bestResult = resOpt.orElse(null);
                return new TestStatusResultLocal(bestReg, bestResult);
            }
        }
        
        for (TestRegistration reg : regs) {
            Optional<TestResult> resOpt = testResultRepository.findByTestRegistration(reg);
            if (resOpt.isPresent()) {
                if (bestReg == null || bestResult == null) {
                    bestReg = reg;
                    bestResult = resOpt.orElse(null);
                }
            }
        }
        
        if (bestReg == null && !regs.isEmpty()) {
            bestReg = regs.get(0);
        }
        
        return new TestStatusResultLocal(bestReg, bestResult);
    }
}
