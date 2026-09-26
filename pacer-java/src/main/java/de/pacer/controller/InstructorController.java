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
            // Requirement 6: Excludes staff-role users from the Enrolled count
            // Demo-run enrollments are not on non-demo runs anyway by construction
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countNonStaff(run));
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
        // Use non-staff enrollments only (Requirement 6: staff users never appear on overview)
        // For demo runs themselves we show their participants; but they don't leak into other runs
        List<CourseRunEnrollment> enrollmentList;
        if ("demo".equals(run.getStatus())) {
            // Demo runs show all non-staff participants enrolled in that demo run
            enrollmentList = courseRunEnrollmentRepository.findByCourseRunWithNonStaffUser(run);
        } else {
            // Non-demo runs should only show enrollments that came from non-demo contexts.
            // The enrollments page directly enrolls/removes, and the exclusion is:
            // Demo-run enrollments don't contribute to Active/Completed run figures (Requirement 6).
            // So we use non-staff enrollments for this specific run.
            enrollmentList = courseRunEnrollmentRepository.findByCourseRunWithNonStaffUser(run);
        }
        
        List<CourseUser> participants = new ArrayList<>();
        for (CourseRunEnrollment e : enrollmentList) {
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
        List<ProgressService.ParticipantOverviewRow> rows = progressService.getInstructorOverview(course, participants);
        List<ProgressService.NextTestSummaryRow> summaryRows = progressService.getNextTestSummary(course, participants);

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed,Test Failures,Open Failures,Days Since Last Attended,Registered Ahead");
            for (ProgressService.ParticipantOverviewRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%d,%s,%s,%s%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed(), row.testFailures(),
                        row.openFailures() != null ? row.openFailures().toString() : "–",
                        row.daysSinceLastAttended() != null ? row.daysSinceLastAttended().toString() : "–",
                        row.registeredAhead() ? "☑" : "");
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("rows", rows);
        model.addAttribute("summaryRows", summaryRows);
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
    }

    // =========================================================================
    // Student detail page (read-only, per-student)
    // =========================================================================

    @GetMapping("/student/{userId}")
    public String studentDetail(@PathVariable String slug,
                                @PathVariable Long userId,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User currentUser = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(currentUser, course);
        requireInstructor(ctx);

        User student = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Student not found"));

        // Verify student is actually a participant of this course
        if (courseUserRepository.findByUserAndCourse(student, course)
                .filter(CourseUser::isParticipant).isEmpty()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Student not a participant of this course");
        }

        // Participant overview data for this student
        List<de.pacer.domain.CourseUser> participants = new ArrayList<>();
        CourseUser cu = courseUserRepository.findByUserAndCourse(student, course).orElse(null);
        if (cu != null) participants.add(cu);
        ProgressService.ParticipantOverviewRow row = progressService.getInstructorOverview(course, participants).stream().findFirst().orElseThrow();

        // Determine next test
        Set<Integer> passedTestNumbers = testResultRepository.findPassedTestNumbersByUser(student, course.getId());
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Test nextTest = null;
        for (Test test : tests) {
            if (!passedTestNumbers.contains(test.getRunningNumber())) {
                nextTest = test;
                break;
            }
        }

        // Course runs this student is enrolled in
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByUserAndCourseId(student, course.getId());

        // Unit progress
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<de.pacer.domain.UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(student, course.getId());
        Map<Long, de.pacer.domain.UnitProgress> progressByUnitId = new HashMap<>();
        for (de.pacer.domain.UnitProgress up : unitProgresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
        }

        // Test history: all registrations for this student across all runs of the course
        List<TestRegistration> testRegistrations = testRegistrationRepository.findByUserAndCourseId(student, course.getId());

        // Sort test registrations by test running number then by test date
        testRegistrations.sort(Comparator
                .comparing((TestRegistration tr) -> tr.getTest().getRunningNumber())
                .thenComparing(tr -> tr.getTestDate().getScheduledAt()));

        List<de.pacer.web.dto.StudentSitting> sittings = new ArrayList<>();
        for (TestRegistration reg : testRegistrations) {
            TestResult result = testResultRepository.findByTestRegistration(reg).orElse(null);
            if (result != null) {
                sittings.add(new de.pacer.web.dto.StudentSitting(
                        reg.getTest(),
                        reg.getTestDate().getScheduledAt().toLocalDate(),
                        result.isAttended() ? true : false,
                        result.getPercentage(),
                        result.getPassed(),
                        result.getNotes(),
                        false
                ));
            } else {
                // No result recorded — awaiting
                sittings.add(new de.pacer.web.dto.StudentSitting(
                        reg.getTest(),
                        reg.getTestDate().getScheduledAt().toLocalDate(),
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
        model.addAttribute("overviewRow", row);
        model.addAttribute("nextTest", nextTest);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("units", units);
        model.addAttribute("progressByUnitId", progressByUnitId);
        model.addAttribute("sittings", sittings);
        model.addAttribute("currentUser", currentUser);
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

        // Allow non-instructors to view the page but not change enrollments
        boolean canEdit = ctx.canInstruct();

        CourseRun run = resolveRun(id, course);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment e : enrollments) enrolledUserIds.add(e.getUser().getId());

        List<CourseUser> available = new ArrayList<>();
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
            if (!enrolledUserIds.contains(cu.getUser().getId())) available.add(cu);
        }

        // All runs of this course (for building candidate move lists per-enrollment)
        List<CourseRun> allCourseRuns = courseRunRepository.findByCourseOrderByStartDate(course);

        // For each enrollment, compute which runs the user could be moved to:
        // All runs except ones they're already enrolled in (including the current one shown on this page).
        Map<Long, List<CourseRun>> candidateRunsByEnrollmentId = new LinkedHashMap<>();
        for (CourseRunEnrollment e : enrollments) {
            User eu = e.getUser();
            List<CourseRun> moveCandidates = new ArrayList<>();
            for (CourseRun candidate : allCourseRuns) {
                // Exclude runs this user is already enrolled in
                if (!courseRunEnrollmentRepository.findByUserAndCourseRun(eu, candidate).isPresent()) {
                    moveCandidates.add(candidate);
                }
            }
            candidateRunsByEnrollmentId.put(e.getId(), moveCandidates);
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

    /** Move a participant's enrollment from one run to another. */
    @PostMapping("/courseruns/{id}/enrollments/{enrollmentId}/move")
    @Transactional
    public String moveToRun(@PathVariable String slug,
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
        CourseRun targetRun = resolveRun(targetRunId, course);

        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(sourceRun.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Verify participant is not already enrolled in target run (Requirement 4)
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(enrollment.getUser(), targetRun).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Participant already enrolled in that run.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        // Move the enrollment: change the course run
        enrollment.setCourseRun(targetRun);

        // Update sequence to match target run's count
        long targetCount = courseRunEnrollmentRepository.countByCourseRun(targetRun);
        enrollment.setSequence((int) targetCount + 1);

        courseRunEnrollmentRepository.save(enrollment);

        String username = enrollment.getUser().getUsername();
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

        // Participants of the course (for adding walk-in)
        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);

        // Tests of the course (for selecting which test to register/change to)
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);

        // Next not-yet-passed test for each participant (to default selections)
        Map<Long, Integer> nextUnpassedByUser = new LinkedHashMap<>();
        for (CourseUser cu : participants) {
            Integer nextNum = testResultRepository.findNextUnpassedTestNumberByUserId(course.getId(), cu.getUser().getId());
            nextUnpassedByUser.put(cu.getUser().getId(), nextNum);
        }

        // Next not-yet-passed test for each registration's participant (for change Test default)
        Map<Long, Integer> nextUnpassedByRegistrationId = new LinkedHashMap<>();
        for (TestRegistration reg : registrations) {
            Integer nextNum = testResultRepository.findNextUnpassedTestNumberByUserId(course.getId(), reg.getUser().getId());
            nextUnpassedByRegistrationId.put(reg.getId(), nextNum);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("participants", participants);
        model.addAttribute("tests", tests);
        model.addAttribute("nextUnpassedByUser", nextUnpassedByUser);
        model.addAttribute("nextUnpassedByRegistrationId", nextUnpassedByRegistrationId);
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
            boolean hasScore = percentageStr != null && !percentageStr.isBlank();
            if (attendedStr == null && !hasScore) continue;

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
            result.setAttended("on".equals(attendedStr) || "true".equals(attendedStr));
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);

            if (percentage != null) {
                result.setPercentage(percentage);
            }

            String passedStr = params.get(prefix + "passed");
            if (passedStr != null && !passedStr.isBlank()) {
                result.setPassed("true".equals(passedStr) || "on".equals(passedStr));
            }

            String notes = params.get(prefix + "notes");
            result.setNotes(notes);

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
    // Add a walk-in participant (register someone who showed up but wasn't registered)
    // =========================================================================

    @PostMapping("/test-dates/{id}/add-participant")
    @Transactional
    public String addParticipant(@PathVariable String slug,
                                 @PathVariable Long id,
                                 @RequestParam("participant_id") Long participantUserId,
                                 @RequestParam(value = "test_id", required = false) Long testId,
                                 @AuthenticationPrincipal UserDetails principal,
                                 RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User participant = userRepository.findById(participantUserId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Participant not found"));

        // Verify the user is actually a participant of this course
        if (courseUserRepository.findByUserAndCourse(participant, course)
                .filter(CourseUser::isParticipant).isEmpty()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is not a participant of this course.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Determine which test to register for
        Test targetTest;
        if (testId != null) {
            // Instructor chose a specific test
            targetTest = testRepository.findById(testId)
                    .filter(t -> t.getCourse().getId().equals(course.getId()))
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Test not found in course"));
        } else {
            // Default to next not-yet-passed test
            Integer nextUnpassed = testResultRepository.findNextUnpassedTestNumberByUserId(course.getId(), participant.getId());
            if (nextUnpassed == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        participant.getUsername() + " has already passed every test. Please choose a test explicitly.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
            // Find the test with that running number
            List<Test> courseTests = testRepository.findByCourseOrderByRunningNumber(course);
            targetTest = courseTests.stream()
                    .filter(t -> t.getRunningNumber() == nextUnpassed)
                    .findFirst()
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Test not found"));
        }

        // Check for duplicate registration (Requirement 9)
        if (testRegistrationRepository.findByUserAndTestAndTestDate(participant, targetTest, testDate).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already registered for " + targetTest.getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Create the registration with no score/pass/fail
        TestRegistration registration = new TestRegistration();
        registration.setUser(participant);
        registration.setTest(targetTest);
        registration.setTestDate(testDate);
        registration.setRegisteredAt(LocalDateTime.now());
        testRegistrationRepository.save(registration);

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
                                          @RequestParam(value = "test_id", required = false) Long testId,
                                          @AuthenticationPrincipal UserDetails principal,
                                          RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Load registration with user and test (to ensure we can access them without open-in-view)
        TestRegistration registration = testRegistrationRepository.findWithTestDateById(registrationId)
                .filter(r -> r.getTestDate().getId().equals(testDate.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Registration not found for this test date"));

        // Determine which test to change to
        Test newTest;
        if (testId != null) {
            // Instructor chose a specific test
            newTest = testRepository.findById(testId)
                    .filter(t -> t.getCourse().getId().equals(course.getId()))
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Test not found in course"));
        } else {
            // Default to next not-yet-passed test
            Integer nextUnpassed = testResultRepository.findNextUnpassedTestNumberByUserId(course.getId(), registration.getUser().getId());
            if (nextUnpassed == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        registration.getUser().getUsername() + " has already passed every test. Please choose a test explicitly.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
            // Find the test with that running number
            List<Test> courseTests = testRepository.findByCourseOrderByRunningNumber(course);
            newTest = courseTests.stream()
                    .filter(t -> t.getRunningNumber() == nextUnpassed)
                    .findFirst()
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Test not found"));
        }

        // Check if already registered for this test on this date (Requirement 9)
        if (testRegistrationRepository.findByUserAndTestAndTestDate(registration.getUser(), newTest, testDate)
                .map(TestRegistration::getId).filter(existingId -> !existingId.equals(registration.getId())).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    registration.getUser().getUsername() + " is already registered for " + newTest.getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Change the test — leave score, pass/fail, attendance and notes intact (Requirement 6)
        registration.setTest(newTest);
        testRegistrationRepository.save(registration);

        redirectAttributes.addFlashAttribute("successMessage",
                registration.getUser().getUsername() + " moved to " + newTest.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
