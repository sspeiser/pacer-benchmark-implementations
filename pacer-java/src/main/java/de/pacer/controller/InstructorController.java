package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import de.pacer.service.ProgressService;
import com.fasterxml.jackson.databind.ObjectMapper;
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
    private final CourseRunRepository courseRunRepository;
    private final CourseRunEnrollmentRepository courseRunEnrollmentRepository;
    private final TestDateRepository testDateRepository;
    private final TestRepository testRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
    private final UserRepository userRepository;
    private final ProgressService progressService;
    private final UnitProgressRepository unitProgressRepository;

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
                                UserRepository userRepository,
                                ProgressService progressService,
                                UnitProgressRepository unitProgressRepository) {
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
        this.userRepository = userRepository;
        this.progressService = progressService;
        this.unitProgressRepository = unitProgressRepository;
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
            // Enrolled count excludes staff-role users and Demo-run enrollments (Requirement 6).
            long enrolled = "demo".equalsIgnoreCase(run.getStatus())
                    ? 0L
                    : courseRunEnrollmentRepository.countNonStaffByCourseRun(run);
            enrollmentCounts.put(run.getId(), enrolled);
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
        ProgressService.CourseRunOverviewResult result = progressService.getCourseRunOverview(course, run, participants);

        // Tests ordered by running number for the next-test summary table.
        List<de.pacer.domain.Test> tests = progressService.findByCourseOrderByRunningNumber(course);
        
        // Convert arrays to lists for easier Thymeleaf access.
        int[] upNextArr = result.upNextByTestId();
        int[] secondPlusArr = result.secondPlusTryByTestId();
        List<Integer> upNextList = new ArrayList<>();
        List<Integer> secondOrLaterList = new ArrayList<>();
        for (int val : upNextArr) upNextList.add(val);
        for (int val : secondPlusArr) secondOrLaterList.add(val);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("rows", result.rows());
        model.addAttribute("upNextList", upNextList);
        model.addAttribute("secondOrLaterList", secondOrLaterList);
        model.addAttribute("tests", tests);
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
    }

    // =========================================================================
    // Student detail page (read-only)
    // =========================================================================

    @GetMapping("/courseruns/{runId}/student/{userId}")
    public String studentDetail(@PathVariable String slug,
                                @PathVariable Long runId,
                                @PathVariable Long userId,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Verify the run belongs to this course
        CourseRun run = resolveRun(runId, course);

        // Resolve target student
        User student = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Student not found"));

        // Allow viewing student detail page as long as they are enrolled in *some* run of this course
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByUserAndCourseId(student, course.getId());
        if (enrollments.isEmpty() && !user.isStaff()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Student not enrolled in this course.");
        }

        // Course runs the student is enrolled in (non-demo only)
        List<CourseRunEnrollment> studentEnrollments = enrollments.stream()
                .filter(e -> !"demo".equalsIgnoreCase(e.getCourseRun().getStatus()))
                .toList();

        // Pace from course_user record; default to "normal"
        String pace = "normal";
        Optional<CourseUser> cuOpt = courseUserRepository.findByUserAndCourse(student, course);
        if (cuOpt.isPresent()) {
            pace = cuOpt.get().getPace();
        }

        // Unit progress: finished and in-progress
        List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(student, course.getId());
        List<UnitProgress> finishedUnits = unitProgresses.stream()
                .filter(up -> up.getFinishedAt() != null)
                .toList();
        List<UnitProgress> inProgressUnits = unitProgresses.stream()
                .filter(up -> up.getStartedAt() != null && up.getFinishedAt() == null)
                .toList();

        // Test history: all registrations for this student across the course (excluding demo runs)
        List<TestRegistration> testRegistrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(student, course.getId());
        testRegistrations.sort(Comparator.comparing(tr -> tr.getTest().getRunningNumber()));

        // Build per-registration detail rows
        List<TestSittingDetail> sittingDetails = new ArrayList<>();
        for (TestRegistration tr : testRegistrations) {
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
            TestResult result = resultOpt.orElse(null);
            String attendance;
            String scorePct;
            String passedStr;
            if (result != null) {
                attendance = result.isAttended() ? "yes" : "no";
                Double pct = result.getPercentage();
                scorePct = pct != null ? pct + "%" : "—";
                Boolean parsed = result.getPassed();
                passedStr = parsed != null ? (parsed ? "passed" : "failed") : "—";
            } else {
                attendance = "awaiting result";
                scorePct = "—";
                passedStr = "awaiting result";
            }
            sittingDetails.add(new TestSittingDetail(
                    tr.getTest().getRunningNumber(),
                    tr.getTest().getTitle(),
                    tr.getTestDate().getScheduledAt(),
                    attendance,
                    scorePct,
                    passedStr,
                    result != null ? result.getNotes() : null
            ));
        }


        // Compute overall stats from the student's full history
        int unitsCompleted = (int) unitProgresses.stream().filter(up -> up.getFinishedAt() != null).count();
        int totalUnitsOnCourse = unitRepository.findByCourseOrderByRunningNumber(course).size();

        Set<Long> passedTestIds = new HashSet<>();
        Set<Long> failedTestIds = new HashSet<>();
        int totalTestFailures = 0;
        long lastAttendedEpochDay = -1;
        for (TestRegistration tr : testRegistrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (result != null && Boolean.TRUE.equals(result.getPassed())) {
                passedTestIds.add(tr.getTest().getId());
            }
            if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                failedTestIds.add(tr.getTest().getId());
                totalTestFailures++;
            }
            if (result != null && result.isAttended()) {
                LocalDate attDate = result.getRecordedAt().toLocalDate();
                long epochDay = attDate.toEpochDay();
                if (lastAttendedEpochDay == -1 || epochDay > lastAttendedEpochDay) {
                    lastAttendedEpochDay = epochDay;
                }
            }
        }
        failedTestIds.removeAll(passedTestIds);

        long daysSinceLastAttended = -1;
        if (lastAttendedEpochDay != -1) {
            daysSinceLastAttended = LocalDate.now().toEpochDay() - lastAttendedEpochDay;
        }

        // Next test: first not-yet-passed test by running number
        List<Test> allTests = testRepository.findByCourseOrderByRunningNumber(course);
        Test nextTest = null;
        for (Test t : allTests) {
            if (!passedTestIds.contains(t.getId())) {
                nextTest = t;
                break;
            }
        }

        // Next unit: first not-yet-completed unit by running number
        List<Unit> allUnits = unitRepository.findByCourseOrderByRunningNumber(course);
        String nextUnitStr = "\u2014"; // em-dash
        for (Unit u : allUnits) {
            boolean foundCompleted = false;
            for (UnitProgress candidate : unitProgresses) {
                if (candidate.getUnit().getId().equals(u.getId()) && candidate.getFinishedAt() == null) {
                    foundCompleted = true;
                    break;
                }
            }
            boolean startedButNotDone = false;
            for (UnitProgress candidate : unitProgresses) {
                if (candidate.getUnit().getId().equals(u.getId()) && candidate.getStartedAt() != null) {
                    foundCompleted = true;
                    break;
                }
            }
            UnitProgress upForUnit = null;
            for (UnitProgress candidate : unitProgresses) {
                if (candidate.getUnit().getId().equals(u.getId())) {
                    upForUnit = candidate;
                    break;
                }
            }
            if (upForUnit == null || upForUnit.getFinishedAt() == null) {
                nextUnitStr = u.getTitle();
                break;
            }
        }

        // Overall status: green / yellow / red based on overdue units and tests
        String overallStatusLabel = "On track";
        String overallStatusCss = "green";

        LocalDateTime now = LocalDateTime.now();
        Map<Long, LocalDateTime> unitSchedule = progressService.buildUnitSchedule(course, pace, student);
        int unitsOverdue = 0;
        for (Unit u : allUnits) {
            UnitProgress upForUnit = null;
            for (UnitProgress candidate : unitProgresses) {
                if (candidate.getUnit().getId().equals(u.getId())) {
                    upForUnit = candidate;
                    break;
                }
            }
            ProgressService.UnitStatus upStatus = progressService.calculateUnitStatus(upForUnit, unitSchedule.get(u.getId()), now);
            if (upStatus == ProgressService.UnitStatus.OVERDUE || upStatus == ProgressService.UnitStatus.BEHIND) unitsOverdue++;
        }
        Map<Long, LocalDateTime> testSchedule = progressService.buildTestSchedule(course, pace, student);
        int testsOverdue = 0;
        for (Test t : allTests) {
            TestRegistration trForTest = null;
            for (TestRegistration tr : testRegistrations) {
                if (tr.getTest().getId().equals(t.getId())) {
                    trForTest = tr;
                    break;
                }
            }
            Optional<TestResult> resOpt = trForTest != null ? testResultRepository.findByTestRegistration(trForTest) : Optional.empty();
            TestResult resultForTest = resOpt.orElse(null);
            ProgressService.TestStatus tsStatus = progressService.calculateTestStatus(trForTest, resultForTest, testSchedule.get(t.getId()), now);
            if (tsStatus == ProgressService.TestStatus.OVERDUE || tsStatus == ProgressService.TestStatus.FAILED) testsOverdue++;
        }
        if (unitsOverdue >= 4 || testsOverdue >= 2) {
            overallStatusLabel = "At risk";
            overallStatusCss = "red";
        } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
            overallStatusLabel = "Behind";
            overallStatusCss = "yellow";
        }

        // Check registered ahead: any future test registration
        boolean registeredAhead = false;
        for (TestRegistration tr : testRegistrations) {
            TestDate td = tr.getTestDate();
            if (td != null && td.getScheduledAt() != null && td.getScheduledAt().isAfter(LocalDateTime.now())) {
                registeredAhead = true;
                break;
            }
        }

        // Compute open failures for the next test
        int openFailures = -1;
        if (nextTest != null) {
            for (TestRegistration tr : testRegistrations) {
                if (tr.getTest().getId().equals(nextTest.getId())) {
                    TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                    if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                        openFailures++;
                    }
                }
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("student", student);
        model.addAttribute("pace", pace);
        // Statistics
        model.addAttribute("courseRunCount", studentEnrollments.size());
        model.addAttribute("unitsCompleted", unitsCompleted);
        model.addAttribute("totalUnits", totalUnitsOnCourse);
        model.addAttribute("testsPassed", passedTestIds.size());
        model.addAttribute("testsRegistered", testRegistrations.stream().map(tr -> tr.getTest()).distinct().count());
        model.addAttribute("totalTestFailures", totalTestFailures);
        model.addAttribute("openFailures", openFailures);
        model.addAttribute("daysSinceLastAttended", daysSinceLastAttended);
        model.addAttribute("registeredAhead", registeredAhead);
        model.addAttribute("nextTest", nextTest);
        model.addAttribute("paceLabel", pace);
        model.addAttribute("overallStatusLabel", overallStatusLabel);
        model.addAttribute("overallStatusCss", overallStatusCss);
        // Course runs enrolled in
        model.addAttribute("studentEnrollments", studentEnrollments);
        // Unit progress
        model.addAttribute("finishedUnits", finishedUnits);
        model.addAttribute("inProgressUnits", inProgressUnits);
        // Test history
        model.addAttribute("testRegistrations", testRegistrations);
        model.addAttribute("sittingDetails", sittingDetails);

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

        CourseRun run = resolveRun(id, course);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment e : enrollments) enrolledUserIds.add(e.getUser().getId());

        List<CourseUser> available = new ArrayList<>();
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
            if (!enrolledUserIds.contains(cu.getUser().getId())) available.add(cu);
        }

        // Move destinations per enrollment: the course's other runs this participant is
        // not already enrolled in (Requirement 4) — never the current run, never one they hold.
        List<CourseRun> allRuns = courseRunRepository.findByCourseOrderByStartDate(course);
        Map<Long, List<CourseRun>> moveCandidates = new HashMap<>();
        for (CourseRunEnrollment e : enrollments) {
            Set<Long> heldRunIds = new HashSet<>();
            for (CourseRunEnrollment ue : courseRunEnrollmentRepository.findByUserAndCourseId(e.getUser(), course.getId())) {
                heldRunIds.add(ue.getCourseRun().getId());
            }
            List<CourseRun> candidates = new ArrayList<>();
            for (CourseRun r : allRuns) {
                if (!heldRunIds.contains(r.getId())) candidates.add(r);
            }
            moveCandidates.put(e.getId(), candidates);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("available", available);
        model.addAttribute("moveCandidates", moveCandidates);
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

        CourseRun run = resolveRun(id, course);
        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        CourseRun target = resolveRun(targetRunId, course);
        User participant = enrollment.getUser();

        // Never move to the run they are being moved from, nor to one they already hold
        // (Requirement 4). Recorded results are untouched — they survive the move (Requirement 3).
        if (!target.getId().equals(run.getId())
                && courseRunEnrollmentRepository.findByUserAndCourseRun(participant, target).isEmpty()) {
            long count = courseRunEnrollmentRepository.countByCourseRun(target);
            CourseRunEnrollment moved = new CourseRunEnrollment();
            moved.setUser(participant);
            moved.setCourseRun(target);
            moved.setSequence((int) count + 1);
            courseRunEnrollmentRepository.save(moved);
            courseRunEnrollmentRepository.delete(enrollment);
        }
        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + participant.getUsername() + " to " + target.getTitle() + ".");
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

        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);
        Map<Long, Long> participantRegIds = new HashMap<>();
        for (TestRegistration reg : registrations) {
            participantRegIds.put(reg.getUser().getId(), reg.getId());
        }

        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);

        // Compute next not-yet-passed test for display defaults (walk-in + change-test)
        Map<Long, Long> nextNotYetPassedByUserId = new HashMap<>();
        for (CourseUser cu : participants) {
            Test next = progressService.getNextNotYetPassedTest(course, cu.getUser());
            if (next != null) nextNotYetPassedByUserId.put(cu.getUser().getId(), next.getId());
        }

        // Serialize to JSON for JavaScript use in the template
        ObjectMapper jsonMapper = new com.fasterxml.jackson.databind.ObjectMapper();
        String nextNotYetPassedJson;
        try {
            nextNotYetPassedJson = jsonMapper.writeValueAsString(nextNotYetPassedByUserId);
        } catch (Exception e) {
            nextNotYetPassedJson = "{}";
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("participants", participants);
        model.addAttribute("tests", tests);
        model.addAttribute("participantRegIds", participantRegIds);
        model.addAttribute("nextNotYetPassedJson", nextNotYetPassedJson);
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
    // Add walk-in registration
    // =========================================================================

    @PostMapping("/test-dates/{id}/results/add-walkin")
    @Transactional
    public String addWalkIn(@PathVariable String slug,
                            @PathVariable Long id,
                            @RequestParam("user_id") Long participantId,
                            @RequestParam(value = "test_id", required = false) String testIdStr,
                            @AuthenticationPrincipal UserDetails principal,
                            RedirectAttributes redirectAttributes) {
        User currentUser = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(currentUser, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User participant = userRepository.findById(participantId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Participant not found"));

        // Resolve which test to register for
        Test targetTest = null;
        if (testIdStr != null && !testIdStr.trim().isEmpty()) {
            try {
                Long selectedTestId = Long.parseLong(testIdStr);
                targetTest = testRepository.findById(selectedTestId)
                        .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Test not found"));
            } catch (NumberFormatException e) {
                // fall through to default
                targetTest = null;
            }
        }
        if (targetTest == null || targetTest.getId() == null) {
            // Default: next not-yet-passed test
            Test defaultTest = progressService.getNextNotYetPassedTest(course, participant);
            if (defaultTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        participant.getUsername() + " has no next not-yet-passed test.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
            targetTest = defaultTest;
        }

        // Check for duplicate registration (same user, same test, same date)
        if (testRegistrationRepository.findByUserAndTestAndTestDate(participant, targetTest, testDate).isPresent()) {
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
    // Change registration's test
    // =========================================================================

    @PostMapping("/test-dates/{id}/results/change-test")
    @Transactional
    public String changeTest(@PathVariable String slug,
                             @PathVariable Long id,
                             @RequestParam("registration_id") Long registrationId,
                             @RequestParam(value = "test_id", required = false) String testIdStr,
                             @AuthenticationPrincipal UserDetails principal,
                             RedirectAttributes redirectAttributes) {
        User currentUser = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(currentUser, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        TestRegistration reg = testRegistrationRepository.findById(registrationId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Registration not found"));

        // Verify this registration is on the same date and course
        if (!reg.getTestDate().getId().equals(testDate.getId())) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Registration not on this test date.");
        }
        CourseRun oldRun = reg.getTestDate().getCourseRun();
        if (!oldRun.getCourse().getId().equals(course.getId())) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Registration belongs to a different course.");
        }

        Test newTest;
        if (testIdStr != null && !testIdStr.trim().isEmpty()) {
            try {
                Long selectedTestId = Long.parseLong(testIdStr);
                newTest = testRepository.findById(selectedTestId)
                        .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Test not found"));
            } catch (NumberFormatException e) {
                // fall through to default
                newTest = null;
            }
        } else {
            newTest = null;
        }
        if (newTest == null || newTest.getId() == null) {
            // Default: next not-yet-passed test for this participant
            Test defaultTest = progressService.getNextNotYetPassedTest(course, reg.getUser());
            if (defaultTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        reg.getUser().getUsername() + " has no next not-yet-passed test.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
            newTest = defaultTest;
        }

        // Verify the new test belongs to the same course
        if (!newTest.getCourse().getId().equals(course.getId())) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Cannot move to a test from a different course.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Check for duplicate registration (same user, same new test, same date)
        if (testRegistrationRepository.findByUserAndTestAndTestDate(reg.getUser(), newTest, testDate).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    reg.getUser().getUsername() + " is already registered for " + newTest.getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Change the test (registration stays on same date, existing result data preserved)
        reg.setTest(newTest);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + reg.getUser().getUsername() + " to " + newTest.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    /** Record holding computed details for a student's test sitting (used by the student detail page). */
    public record TestSittingDetail(
            int testNumber,
            String testTitle,
            java.time.LocalDateTime testDate,
            String attendance,       // "yes", "no", or "awaiting result"
            String scorePct,         // e.g. "75%" or "—"
            String passedResult,     // "passed", "failed", or "—"
            String note              // may be null/empty
    ) {}
}
