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
import java.time.ZoneId;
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
    private final LearningGoalRepository learningGoalRepository;
    private final LearningGoalProgressRepository learningGoalProgressRepository;
    private final CourseRunRepository courseRunRepository;
    private final CourseRunEnrollmentRepository courseRunEnrollmentRepository;
    private final TestDateRepository testDateRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
    private final TestRepository testRepository;
    private final UnitProgressRepository unitProgressRepository;
    private final UserRepository userRepository;
    private final ProgressService progressService;

    public InstructorController(CourseRepository courseRepository,
                                CourseUserRepository courseUserRepository,
                                CourseAccessRequestRepository accessRequestRepository,
                                UnitRepository unitRepository,
                                LearningGoalRepository learningGoalRepository,
                                LearningGoalProgressRepository learningGoalProgressRepository,
                                CourseRunRepository courseRunRepository,
                                CourseRunEnrollmentRepository courseRunEnrollmentRepository,
                                TestDateRepository testDateRepository,
                                TestRegistrationRepository testRegistrationRepository,
                                TestResultRepository testResultRepository,
                                TestRepository testRepository,
                                UnitProgressRepository unitProgressRepository,
                                UserRepository userRepository,
                                ProgressService progressService) {
        this.courseRepository = courseRepository;
        this.courseUserRepository = courseUserRepository;
        this.accessRequestRepository = accessRequestRepository;
        this.unitRepository = unitRepository;
        this.learningGoalRepository = learningGoalRepository;
        this.learningGoalProgressRepository = learningGoalProgressRepository;
        this.courseRunRepository = courseRunRepository;
        this.courseRunEnrollmentRepository = courseRunEnrollmentRepository;
        this.testDateRepository = testDateRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.testResultRepository = testResultRepository;
        this.testRepository = testRepository;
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
            // Exclude staff users from Enrolled count (Requirement 6)
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countNonStaffByCourseRun(run));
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
        ProgressService.RunOverviewResult result = progressService.getRunOverview(course, participants);

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,"
                    + "Goals Achieved,Total Goals,Tests Registered,Tests Passed,"
                    + "Test Failures,Open Failures,Days Since Last Attended,"
                    + "Registered Ahead,Status,Course Runs");
            for (ProgressService.RunParticipantRow row : result.participants()) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%b,%s,%d%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed(),
                        row.testFailures(),
                        row.openFailures() != null ? row.openFailures() : -1,
                        row.daysSinceLastAttended() != null ? row.daysSinceLastAttended() : -1,
                        row.hasFutureRegistration(),
                        row.status().label(), row.courseRunsCount());
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("rows", result.participants());
        model.addAttribute("summary", result.testSummary());
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
    }

    // =========================================================================
    // Student detail (read-only, whole history)
    // =========================================================================

    @GetMapping("/student/{userId}")
    @Transactional(readOnly = true)
    public String studentDetail(@PathVariable String slug,
                                @PathVariable Long userId,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Resolve the student within this course
        CourseUser studentCu = courseUserRepository.findByUserAndCourse(
                userRepository.findById(userId).orElseThrow(), course)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Student not found in this course"));
        User student = studentCu.getUser();

        String pace = studentCu.getPace();

        // --- Compute statistics (same as RunParticipantRow) ---
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        LocalDateTime now = LocalDateTime.now();
        LocalDate today = LocalDate.now(ZoneId.of("Europe/Berlin"));

        // Unit progress
        List<UnitProgress> unitProgresses =
                unitProgressRepository.findByUserAndCourseIdFetchUnit(student, course.getId());
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        int started = 0, completed = 0;
        for (UnitProgress up : unitProgresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
            if (up.getStartedAt() != null) started++;
            if (up.getFinishedAt() != null) completed++;
        }

        // Goals
        List<LearningGoalProgress> goalProgresses =
                learningGoalProgressRepository.findByUserAndCourseId(student, course.getId());
        int goalsAchieved = goalProgresses.size();
        int totalGoals = 0;
        for (Unit unit : units) {
            totalGoals += learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
        }

        // Test data across non-Demo runs
        List<TestRegistration> allRegistrations =
                testRegistrationRepository.findWithTestDateAndCourseRunByUserAndCourseId(
                        student, course.getId());

        Set<Integer> registeredRunningNumbers = new HashSet<>();
        Map<Integer, Boolean> passedByRunningNumber = new HashMap<>();
        Map<Integer, Integer> failureCountByRn = new HashMap<>();
        LocalDate lastAttendedDate = null;
        boolean hasFutureReg = false;

        for (TestRegistration tr : allRegistrations) {
            String runStatus = tr.getTestDate().getCourseRun().getStatus();
            if ("demo".equalsIgnoreCase(runStatus)) continue;

            int rn = tr.getTest().getRunningNumber();
            registeredRunningNumbers.add(rn);

            if (tr.getTestDate().getScheduledAt().isAfter(now)) {
                hasFutureReg = true;
            }

            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
            if (resultOpt.isPresent()) {
                TestResult r = resultOpt.get();
                if (Boolean.TRUE.equals(r.getPassed())) {
                    passedByRunningNumber.put(rn, true);
                }
                if (r.isAttended() && Boolean.FALSE.equals(r.getPassed())) {
                    failureCountByRn.merge(rn, 1, Integer::sum);
                }
                if (r.isAttended()) {
                    LocalDate td = tr.getTestDate().getScheduledAt().toLocalDate();
                    if (lastAttendedDate == null || td.isAfter(lastAttendedDate)) {
                        lastAttendedDate = td;
                    }
                }
            }
        }

        int totalFailures = failureCountByRn.values().stream()
                .mapToInt(Integer::intValue).sum();
        int registered = registeredRunningNumbers.size();
        int passed = (int) passedByRunningNumber.values().stream().filter(v -> v).count();

        // Next test
        String nextTestTitle = null;
        for (Test test : tests) {
            if (!Boolean.TRUE.equals(
                    passedByRunningNumber.getOrDefault(test.getRunningNumber(), false))) {
                nextTestTitle = test.getTitle();
                break;
            }
        }

        // Open failures
        Integer openFailuresValue = null;
        if (nextTestTitle != null) {
            for (Test t : tests) {
                if (t.getTitle().equals(nextTestTitle)) {
                    openFailuresValue = failureCountByRn.getOrDefault(t.getRunningNumber(), 0);
                    break;
                }
            }
        }

        // Days since last attended
        Integer daysSinceLastAttendedValue = null;
        if (lastAttendedDate != null) {
            daysSinceLastAttendedValue = (int) java.time.temporal.ChronoUnit.DAYS
                    .between(lastAttendedDate, today);
        }

        // Course runs count (non-Demo)
        List<CourseRunEnrollment> studentEnrollments =
                courseRunEnrollmentRepository.findByUserAndCourseId(student, course.getId());
        int courseRunsCount = 0;
        for (CourseRunEnrollment e : studentEnrollments) {
            if (!"demo".equalsIgnoreCase(e.getCourseRun().getStatus())) {
                courseRunsCount++;
            }
        }

        // Overdue / status computation
        Map<Long, LocalDateTime> unitSchedule = progressService.buildUnitSchedule(course, pace, student);
        int unitsOverdue = 0;
        for (Unit unit : units) {
            ProgressService.UnitStatus uStatus = progressService.calculateUnitStatus(
                    progressByUnitId.get(unit.getId()),
                    unitSchedule.get(unit.getId()), now);
            if (uStatus == ProgressService.UnitStatus.OVERDUE || uStatus == ProgressService.UnitStatus.BEHIND) unitsOverdue++;
        }

        Map<Long, LocalDateTime> testSchedule = progressService.buildTestSchedule(course, pace, student);
        int testsOverdue = 0;
        for (Test test : tests) {
            boolean hasPass = Boolean.TRUE.equals(
                    passedByRunningNumber.getOrDefault(test.getRunningNumber(), false));
            boolean hasFail = failureCountByRn.containsKey(test.getRunningNumber())
                    && !Boolean.TRUE.equals(passedByRunningNumber.get(test.getRunningNumber()));
            boolean isReg = registeredRunningNumbers.contains(test.getRunningNumber());

            ProgressService.TestStatus tStatus;
            if (hasPass) {
                tStatus = ProgressService.TestStatus.PASSED;
            } else if (hasFail) {
                tStatus = ProgressService.TestStatus.FAILED;
            } else if (isReg) {
                tStatus = ProgressService.TestStatus.PENDING_GRADE;
            } else {
                boolean overdue = testSchedule.containsKey(test.getId())
                        && now.isAfter(testSchedule.get(test.getId()));
                tStatus = overdue ? ProgressService.TestStatus.OVERDUE : ProgressService.TestStatus.NOT_REGISTERED;
            }

            if (tStatus == ProgressService.TestStatus.OVERDUE || tStatus == ProgressService.TestStatus.FAILED) testsOverdue++;
        }

        ProgressService.ParticipantStatus overallStatus;
        if (unitsOverdue >= 4 || testsOverdue >= 2) {
            overallStatus = ProgressService.ParticipantStatus.RED;
        } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
            overallStatus = ProgressService.ParticipantStatus.YELLOW;
        } else {
            overallStatus = ProgressService.ParticipantStatus.GREEN;
        }

        // --- Course runs the student is enrolled in (for the listing) ---
        List<CourseRunEnrollment> runList =
                courseRunEnrollmentRepository.findByUserAndCourseId(student, course.getId());

        // --- Unit progress details (finished vs in-progress) ---
        List<UnitProgress> finishedUnits = new ArrayList<>();
        List<UnitProgress> inProgressUnits = new ArrayList<>();
        for (UnitProgress up : unitProgresses) {
            if (up.getFinishedAt() != null) {
                finishedUnits.add(up);
            } else if (up.getStartedAt() != null) {
                inProgressUnits.add(up);
            }
        }

        // Sort: finished by finish date desc, in-progress by start date desc
        finishedUnits.sort(Comparator.comparing(UnitProgress::getFinishedAt).reversed());
        inProgressUnits.sort(Comparator.comparing(UnitProgress::getStartedAt).reversed());

        // --- Test history: all registrations ordered by test date (most recent first) ---
        // Use the fully-eager query so reg.test and reg.testDate are accessible without open-in-view.
        List<TestRegistration> historyRegs =
                testRegistrationRepository.findWithAllForHistoryByUserAndCourseId(student, course.getId());
        historyRegs.sort((a, b) -> b.getTestDate().getScheduledAt().compareTo(a.getTestDate().getScheduledAt()));

        // Build a map of registrationId -> TestResult for the template
        Map<Long, TestResult> resultByRegId = new HashMap<>();
        for (TestRegistration tr : historyRegs) {
            testResultRepository.findByTestRegistration(tr).ifPresent(r -> resultByRegId.put(tr.getId(), r));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("student", student);
        model.addAttribute("pace", pace);
        model.addAttribute("unitsStarted", started);
        model.addAttribute("unitsCompleted", completed);
        model.addAttribute("totalUnits", units.size());
        model.addAttribute("goalsAchieved", goalsAchieved);
        model.addAttribute("totalGoals", totalGoals);
        model.addAttribute("testsRegistered", registered);
        model.addAttribute("testsPassed", passed);
        model.addAttribute("testFailures", totalFailures);
        model.addAttribute("openFailures", openFailuresValue);
        model.addAttribute("daysSinceLastAttended", daysSinceLastAttendedValue);
        model.addAttribute("hasFutureRegistration", hasFutureReg);
        model.addAttribute("nextTest", nextTestTitle);
        model.addAttribute("overallStatus", overallStatus);
        model.addAttribute("courseRunsCount", courseRunsCount);
        model.addAttribute("runList", runList);
        model.addAttribute("finishedUnits", finishedUnits);
        model.addAttribute("inProgressUnits", inProgressUnits);
        model.addAttribute("testHistory", historyRegs);
        model.addAttribute("resultByRegId", resultByRegId);
        model.addAttribute("currentUser", user);
        return "courses/student_detail";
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

        // Non-instructors can view the page but cannot change enrollments.
        boolean canEdit = ctx.canInstruct();
        if (!canEdit) {
            model.addAttribute("errorMessage", "Only instructors can change enrollments.");
        }

        CourseRun run = resolveRun(id, course);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment e : enrollments) enrolledUserIds.add(e.getUser().getId());

        List<CourseUser> available = new ArrayList<>();
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
            if (!enrolledUserIds.contains(cu.getUser().getId())) available.add(cu);
        }

        // Build candidate-run lists per enrolled user for the "Move to another run" control.
        // Candidate = all course runs minus those the user is already enrolled in.
        List<CourseRun> allRuns = courseRunRepository.findByCourseWithInstructor(course);
        Map<Long, List<CourseRun>> candidateRunsByEnrollmentId = new HashMap<>();
        for (CourseRunEnrollment e : enrollments) {
            Set<Long> userEnrolledRunIds = new HashSet<>();
            List<CourseRunEnrollment> userEnrs = courseRunEnrollmentRepository.findByUserAndCourseId(
                    e.getUser(), course.getId());
            for (CourseRunEnrollment ue : userEnrs) {
                userEnrolledRunIds.add(ue.getCourseRun().getId());
            }
            List<CourseRun> candidates = new ArrayList<>();
            for (CourseRun cr : allRuns) {
                if (!userEnrolledRunIds.contains(cr.getId())) candidates.add(cr);
            }
            candidateRunsByEnrollmentId.put(e.getId(), candidates);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("available", available);
        model.addAttribute("candidateRunsByEnrollmentId", candidateRunsByEnrollmentId);
        model.addAttribute("canEdit", canEdit);
        model.addAttribute("currentUser", user);
        return "courses/course_run_enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments/enroll")
    @Transactional
    public String enrollInRun(@PathVariable String slug,
                              @PathVariable Long id,
                              @RequestParam(value = "course_user_id", required = false) Long courseUserId,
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
        if (courseUserId == null) {
            redirectAttributes.addFlashAttribute("errorMessage", "No participant selected.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }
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

    @PostMapping("/courseruns/{id}/enrollments/{enrollmentId}/move")
    @Transactional
    public String moveParticipant(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @PathVariable Long enrollmentId,
                                  @RequestParam("target_run_id") Long targetRunId,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun sourceRun = resolveRun(id, course);
        CourseRun targetRun = courseRunRepository.findWithCourseById(targetRunId)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(sourceRun.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        String username = enrollment.getUser().getUsername();
        User targetUser = enrollment.getUser();

        // Delete from source run
        courseRunEnrollmentRepository.delete(enrollment);

        // Enroll in target run
        long count = courseRunEnrollmentRepository.countByCourseRun(targetRun);
        CourseRunEnrollment newEnrollment = new CourseRunEnrollment();
        newEnrollment.setUser(targetUser);
        newEnrollment.setCourseRun(targetRun);
        newEnrollment.setSequence((int) count + 1);
        courseRunEnrollmentRepository.save(newEnrollment);

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + username + " to " + targetRun.getTitle() + ".");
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
     * Find the participant's next not-yet-passed test — lowest-numbered test in the
     * course for which they have no recorded passing result (attended + passed).
     */
    private Test findNextNotPassedTest(Course course, User participant) {
        Set<Long> passedIds = testResultRepository.findPassedTestIdsByUser(participant);
        List<Test> allTests = testRepository.findByCourseOrderByRunningNumber(course);
        for (Test t : allTests) {
            if (!passedIds.contains(t.getId())) {
                return t;
            }
        }
        return null; // all tests passed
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

        // All course tests (for dropdowns in walk-in / change-test controls)
        List<Test> allTests = testRepository.findByCourseOrderByRunningNumber(course);

        // All participants of the course — shown in walk-in select.
        // Duplicate check happens server-side: a participant cannot be registered
        // twice for the same test on the same date (Requirement 9).
        List<User> allParticipants = new ArrayList<>();
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
            allParticipants.add(cu.getUser());
        }

        // Next not-yet-passed test per participant (for walk-in defaults)
        Map<Long, Test> nextNotPassedByUserId = new HashMap<>();
        for (User p : allParticipants) {
            Test next = findNextNotPassedTest(course, p);
            if (next != null) nextNotPassedByUserId.put(p.getId(), next);
        }

        // Next not-yet-passed test per registration's participant (for change-test defaults)
        Map<Long, Test> nextNotPassedByRegistrationId = new HashMap<>();
        for (TestRegistration reg : registrations) {
            Test next = findNextNotPassedTest(course, reg.getUser());
            if (next != null) nextNotPassedByRegistrationId.put(reg.getId(), next);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("allTests", allTests);
        model.addAttribute("allParticipants", allParticipants);
        model.addAttribute("nextNotPassedByUserId", nextNotPassedByUserId);
        model.addAttribute("nextNotPassedByRegistrationId", nextNotPassedByRegistrationId);
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    /** Add a walk-in participant to the current test date. */
    @PostMapping("/test-dates/{id}/results/add-walkin")
    @Transactional
    public String addWalkIn(@PathVariable String slug,
                            @PathVariable Long id,
                            @RequestParam("participant_user_id") Long participantUserId,
                            @RequestParam(required = false) String testIdStr,
                            @AuthenticationPrincipal UserDetails principal,
                            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User participant = userRepository.findById(participantUserId).orElseThrow();

        // Resolve the target test: either explicitly chosen, or next not-yet-passed
        Test targetTest;
        if (testIdStr != null && !testIdStr.isBlank()) {
            targetTest = testRepository.findById(Long.parseLong(testIdStr))
                    .filter(t -> t.getCourse().getId().equals(course.getId()))
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        } else {
            targetTest = findNextNotPassedTest(course, participant);
            if (targetTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "Cannot add " + participant.getUsername()
                        + ": has passed all tests — please choose a test explicitly.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
        }

        // Duplicate check: refuse if already registered for that test on this date
        if (testRegistrationRepository.findByUserAndTestAndTestDate(participant, targetTest, testDate).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already registered for "
                    + targetTest.getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Create registration (no result — attended/score/passed all empty)
        TestRegistration reg = new TestRegistration();
        reg.setUser(participant);
        reg.setTest(targetTest);
        reg.setTestDate(testDate);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                "Registered " + participant.getUsername() + " for " + targetTest.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    /** Change a registration's test (on the same test date). */
    @PostMapping("/test-dates/{id}/results/change-test")
    @Transactional
    public String changeRegistrationTest(@PathVariable String slug,
                                         @PathVariable Long id,
                                         @RequestParam("registration_id") Long registrationId,
                                         @RequestParam(required = false) String testIdStr,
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

        // Resolve the target test: either explicitly chosen, or next not-yet-passed
        Test targetTest;
        if (testIdStr != null && !testIdStr.isBlank()) {
            targetTest = testRepository.findById(Long.parseLong(testIdStr))
                    .filter(t -> t.getCourse().getId().equals(course.getId()))
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        } else {
            targetTest = findNextNotPassedTest(course, reg.getUser());
            if (targetTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "Cannot change test for " + reg.getUser().getUsername()
                        + ": has passed all tests — please choose a test explicitly.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
        }

        // If already registered for this test on this date, nothing to change
        if (reg.getTest().getId().equals(targetTest.getId())) {
            redirectAttributes.addFlashAttribute("successMessage",
                    reg.getUser().getUsername() + " is already registered for " + targetTest.getTitle() + ".");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Duplicate check: refuse if another registration for same user+test+date exists
        if (testRegistrationRepository.findByUserAndTestAndTestDate(reg.getUser(), targetTest, testDate)
                .filter(existing -> !existing.getId().equals(reg.getId())).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    reg.getUser().getUsername() + " is already registered for "
                    + targetTest.getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Change the test — leave score, pass/fail, attendance, notes intact
        Test oldTest = reg.getTest();
        reg.setTest(targetTest);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + reg.getUser().getUsername()
                + " from " + oldTest.getTitle() + " to " + targetTest.getTitle() + ".");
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
            boolean hasScore = percentageStr != null && !percentageStr.isBlank();
            String notesValue = params.get(prefix + "notes");
            boolean hasNotes = notesValue != null && !notesValue.isBlank();
            if (attendedStr == null && !hasScore && !hasNotes) continue;

            Double percentage = null;
            if (hasScore) {
                try {
                    percentage = Double.parseDouble(percentageStr.trim().replace(',', '.'));
                } catch (NumberFormatException ignored) {}
                if (percentage == null || percentage < 0 || percentage > 100) {
                    rejected.add(reg.getUser().getDisplayName() + " (\"" + percentageStr.trim() + "\")");
                    continue;
                }
            }

            TestResult result = testResultRepository.findByTestRegistration(reg)
                    .orElse(new TestResult());
            result.setTestRegistration(reg);

            // Only update attendance if the checkbox was present in the form submission
            if (attendedStr != null) {
                result.setAttended("on".equals(attendedStr) || "true".equals(attendedStr));
            }
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);

            if (percentage != null) {
                result.setPercentage(percentage);
            }

            String passedStr = params.get(prefix + "passed");
            if (passedStr != null && !passedStr.isBlank()) {
                result.setPassed("true".equals(passedStr) || "on".equals(passedStr));
            }

            // Notes: always update when this row is processed
            result.setNotes(notesValue);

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
}
