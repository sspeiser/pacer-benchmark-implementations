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

    private void requireAccess(CourseContext ctx) {
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
        }
    }

    /** The message shown to, and returned to, a non-instructor who tries to change enrollments. */
    static final String ENROLLMENT_DENIED = "Only instructors can change enrollments.";

    /**
     * Guards an enrollment mutation: an instructor of the course (or a staff user) proceeds;
     * anyone else is refused and redirected back to the enrollments page carrying
     * {@link #ENROLLMENT_DENIED}. Returns the redirect view name, or {@code null} to proceed.
     */
    private String denyEnrollmentChange(CourseContext ctx, String slug, Long runId,
                                        RedirectAttributes redirectAttributes) {
        if (ctx.canInstruct()) return null;
        redirectAttributes.addFlashAttribute("errorMessage", ENROLLMENT_DENIED);
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/enrollments";
    }

    /**
     * Exposes, to the left-hand instructor menu, the Active runs the signed-in user is
     * the assigned instructor of — each linking directly to that run's overview. Runs on
     * every instructor page so the menu is consistent; harmless for redirect/CSV handlers.
     */
    @ModelAttribute
    public void addInstructorRuns(@PathVariable(required = false) String slug,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model) {
        if (slug == null || principal == null) return;
        User user = userRepository.findByEmail(principal.getUsername()).orElse(null);
        Course course = courseRepository.findBySlug(slug).orElse(null);
        if (user == null || course == null) return;
        List<CourseRun> myActiveRuns = new ArrayList<>();
        for (CourseRun run : courseRunRepository.findByCourseWithInstructor(course)) {
            if (!"active".equalsIgnoreCase(run.getStatus())) continue;
            if (run.getInstructor() == null || !run.getInstructor().getId().equals(user.getId())) continue;
            myActiveRuns.add(run);
        }
        myActiveRuns.sort(COURSE_RUN_ORDER);
        model.addAttribute("instructorRuns", myActiveRuns);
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
    // Student detail (read-only)
    // =========================================================================

    @GetMapping("/students/{userId}")
    public String studentDetail(@PathVariable String slug,
                                @PathVariable Long userId,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        User student = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Student not found"));
        CourseUser cu = courseUserRepository.findByUserAndCourse(student, course)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Student not in course"));

        ProgressService.StudentDetail detail = progressService.getStudentDetail(course, student, cu.getPace());
        if (detail == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Student not found");
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("detail", detail);
        model.addAttribute("currentUser", user);
        return "courses/student_detail";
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
    private static final List<String> STUDY_PROGRAMS = List.of("BIF", "BWI");
    private static final List<String> COURSE_LEVELS = List.of("PRO-1", "PRO-2");
    private static final Set<String> STATUSES = Set.of("active", "completed", "demo");
    private static final String SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS.";

    // Sort order: semester descending (unset last), then study program ascending,
    // then course level ascending.
    private static final Comparator<CourseRun> COURSE_RUN_ORDER = (a, b) -> {
        int c = compareSemesterDesc(a.getSemester(), b.getSemester());
        if (c != 0) return c;
        c = compareAscNullsLast(a.getStudyProgram(), b.getStudyProgram());
        if (c != 0) return c;
        return compareAscNullsLast(a.getCourseLevel(), b.getCourseLevel());
    };

    private static boolean isBlank(String s) { return s == null || s.isBlank(); }

    private static int compareSemesterDesc(String a, String b) {
        boolean na = isBlank(a), nb = isBlank(b);
        if (na && nb) return 0;
        if (na) return 1;   // unset semester sorts last
        if (nb) return -1;
        return b.compareTo(a); // descending
    }

    private static int compareAscNullsLast(String a, String b) {
        boolean na = isBlank(a), nb = isBlank(b);
        if (na && nb) return 0;
        if (na) return 1;
        if (nb) return -1;
        return a.compareTo(b);
    }

    /** Every staff user of the application together with every instructor of the course. */
    private List<User> instructorCandidates(Course course, User currentAssigned) {
        Map<Long, User> byId = new LinkedHashMap<>();
        for (User u : userRepository.findStaffUsers()) {
            byId.put(u.getId(), u);
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            byId.put(cu.getUser().getId(), cu.getUser());
        }
        if (currentAssigned != null) {
            byId.putIfAbsent(currentAssigned.getId(), currentAssigned);
        }
        List<User> list = new ArrayList<>(byId.values());
        list.sort(Comparator.comparing(User::getUsername, String.CASE_INSENSITIVE_ORDER));
        return list;
    }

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

        // Status filter: Active / Completed / Demo / All (default All shows every run).
        if (!"all".equalsIgnoreCase(statusFilter)) {
            runs.removeIf(r -> !statusFilter.equalsIgnoreCase(r.getStatus()));
        }
        // Scope: My runs / All runs (default All runs). "mine" keeps runs whose
        // assigned instructor is the current user.
        if ("mine".equalsIgnoreCase(scope)) {
            runs.removeIf(r -> r.getInstructor() == null || !r.getInstructor().getId().equals(user.getId()));
        }

        runs.sort(COURSE_RUN_ORDER);

        // Enrolled figure excludes staff-role users and every enrollment made in a
        // Demo run, so neither leaks into a real run's progression figures
        // (Requirement 6). A Demo run therefore shows no genuine participants.
        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Long> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            long enrolled = "demo".equalsIgnoreCase(run.getStatus())
                    ? 0L
                    : courseRunEnrollmentRepository.countByCourseRunExcludingStaff(run);
            enrollmentCounts.put(run.getId(), enrolled);
            testDateCounts.put(run.getId(), testDateRepository.countByCourseRun(run));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("statusFilter", statusFilter.toLowerCase());
        model.addAttribute("scope", scope.toLowerCase());
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course run create / edit
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String createCourseRunForm(@PathVariable String slug,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = new CourseRun();
        run.setStatus("active");
        run.setWeeks(12);
        run.setTestDateCount(6);
        run.setExcludedWeeks("[]");

        populateFormModel(model, ctx, course, user, run, "create");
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
        String error = bindCourseRun(run, params, course);
        if (error != null) {
            populateFormModel(model, ctx, course, user, run, "create");
            model.addAttribute("errorMessage", error);
            return "courses/course_run_form";
        }
        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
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

        CourseRun run = courseRunRepository.findWithInstructorAndCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        populateFormModel(model, ctx, course, user, run, "edit");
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

        CourseRun run = courseRunRepository.findWithInstructorAndCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        String error = bindCourseRun(run, params, course);
        if (error != null) {
            populateFormModel(model, ctx, course, user, run, "edit");
            model.addAttribute("errorMessage", error);
            return "courses/course_run_form";
        }
        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    private void populateFormModel(Model model, CourseContext ctx, Course course,
                                   User user, CourseRun run, String formMode) {
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("formMode", formMode);
        model.addAttribute("instructors", instructorCandidates(course, run.getInstructor()));
        model.addAttribute("studyPrograms", STUDY_PROGRAMS);
        model.addAttribute("courseLevels", COURSE_LEVELS);
        model.addAttribute("currentUser", user);
    }

    /**
     * Applies the submitted form values to {@code run}, returning an error message
     * (and leaving the run unsaved) when validation fails, or {@code null} on success.
     * The run's identity attributes are left unset when their field is blank — no
     * value is fabricated, so a run can be saved still needing review.
     */
    private String bindCourseRun(CourseRun run, Map<String, String> params, Course course) {
        String title = trimToNull(params.get("title"));
        String semester = trimToNull(params.get("semester"));
        String studyProgram = trimToNull(params.get("study_program"));
        String courseLevel = trimToNull(params.get("course_level"));
        String status = trimToNull(params.get("status"));
        if (status == null || !STATUSES.contains(status.toLowerCase())) {
            status = "active";
        }
        status = status.toLowerCase();

        // Semester format rule — enforced for every status except Demo. A blank
        // semester leaves the attribute unset (Needs review) rather than failing.
        if (!"demo".equals(status) && semester != null && !SEMESTER_PATTERN.matcher(semester).matches()) {
            return SEMESTER_ERROR;
        }

        run.setTitle(title);
        run.setSemester(semester);
        run.setStudyProgram(studyProgram != null && STUDY_PROGRAMS.contains(studyProgram) ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && COURSE_LEVELS.contains(courseLevel) ? courseLevel : null);
        run.setStatus(status);

        String instructorId = trimToNull(params.get("instructor"));
        if (instructorId == null) {
            run.setInstructor(null);
        } else {
            User instructor = userRepository.findById(Long.valueOf(instructorId)).orElse(null);
            run.setInstructor(instructor);
        }

        LocalDate start = parseDate(params.get("start_date"));
        LocalDate end = parseDate(params.get("end_date"));
        if (start != null) run.setStartDate(start);
        if (end != null) run.setEndDate(end);

        String weeks = trimToNull(params.get("weeks"));
        if (weeks != null) run.setWeeks(Integer.parseInt(weeks));
        String testDateCount = trimToNull(params.get("test_date_count"));
        if (testDateCount != null) run.setTestDateCount(Integer.parseInt(testDateCount));

        run.setExcludedWeeks(normalizeExcludedWeeks(params.get("excluded_weeks")));
        return null;
    }

    private static String trimToNull(String s) {
        if (s == null) return null;
        String t = s.trim();
        return t.isEmpty() ? null : t;
    }

    private static LocalDate parseDate(String s) {
        String t = trimToNull(s);
        return t == null ? null : LocalDate.parse(t);
    }

    private static String normalizeExcludedWeeks(String raw) {
        if (raw == null || raw.isBlank()) return "[]";
        List<Integer> weeks = new ArrayList<>();
        for (String part : raw.split("[,\\s]+")) {
            String p = part.trim();
            if (p.isEmpty()) continue;
            try {
                weeks.add(Integer.parseInt(p));
            } catch (NumberFormatException ignored) {}
        }
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < weeks.size(); i++) {
            if (i > 0) sb.append(", ");
            sb.append(weeks.get(i));
        }
        return sb.append("]").toString();
    }

    // =========================================================================
    // Course run test dates page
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
    // Course run overview (participants scoped to this run)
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

        CourseRun run = courseRunRepository.findWithInstructorAndCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<CourseUser> enrolled = enrolledParticipants(run, course);
        ProgressService.RunOverview overview = progressService.getRunOverview(course, enrolled);
        List<ProgressService.RunParticipantRow> rows = overview.rows();

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Tests Registered,Tests Passed,Test Failures,Status");
            for (ProgressService.RunParticipantRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%s%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.testsRegistered(), row.testsPassed(), row.testFailures(),
                        row.status().label());
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("rows", rows);
        model.addAttribute("summary", overview.summary());
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
    }

    // =========================================================================
    // Course run enrollments (instructor enrolls / removes run participants)
    // =========================================================================

    @GetMapping("/courseruns/{id}/enrollments")
    public String courseRunEnrollments(@PathVariable String slug,
                                       @PathVariable Long id,
                                       @AuthenticationPrincipal UserDetails principal,
                                       Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        // Viewing the roster is open to any participant (Non-Goals); only the enroll/move/
        // remove controls are instructor-only, gated below via canManage.
        requireAccess(ctx);
        boolean canManage = ctx.canInstruct();

        CourseRun run = courseRunRepository.findWithInstructorAndCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment e : enrollments) {
            enrolledUserIds.add(e.getUser().getId());
        }

        // Course participants not yet enrolled in this run, offered in the enroll select.
        List<CourseUser> candidates = new ArrayList<>();
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
            if (!enrolledUserIds.contains(cu.getUser().getId())) {
                candidates.add(cu);
            }
        }

        // Move-to-another-run destinations, per enrollment: the course's other runs
        // this participant is not already enrolled in — never the run being moved from,
        // never a run they already hold (Requirement 4).
        List<CourseRun> allRuns = courseRunRepository.findByCourseOrderByStartDate(course);
        Map<Long, List<CourseRun>> moveCandidates = new HashMap<>();
        for (CourseRunEnrollment e : enrollments) {
            Set<Long> heldRunIds = new HashSet<>();
            for (CourseRunEnrollment ue : courseRunEnrollmentRepository.findByUserAndCourseId(e.getUser(), course.getId())) {
                heldRunIds.add(ue.getCourseRun().getId());
            }
            List<CourseRun> targets = new ArrayList<>();
            for (CourseRun r : allRuns) {
                if (!heldRunIds.contains(r.getId())) targets.add(r);
            }
            moveCandidates.put(e.getId(), targets);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("candidates", candidates);
        model.addAttribute("moveCandidates", moveCandidates);
        model.addAttribute("canManage", canManage);
        model.addAttribute("enrollmentDeniedMessage", ENROLLMENT_DENIED);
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
        String denied = denyEnrollmentChange(ctx, slug, id, redirectAttributes);
        if (denied != null) return denied;

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseUser cu = courseUserRepository.findById(courseUserId)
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
        redirectAttributes.addFlashAttribute("successMessage",
                "Enrolled " + cu.getUser().getUsername() + " in " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments/remove")
    @Transactional
    public String removeFromRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @RequestParam("enrollment_id") Long enrollmentId,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        String denied = denyEnrollmentChange(ctx, slug, id, redirectAttributes);
        if (denied != null) return denied;

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        String username = enrollment.getUser().getUsername();
        courseRunEnrollmentRepository.delete(enrollment);
        redirectAttributes.addFlashAttribute("successMessage",
                "Removed " + username + " from " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments";
    }

    /**
     * Moves a participant's enrollment on {@code run} to another run of the same course.
     * Only the enrollment's run changes; every recorded test result stays untouched, so
     * the participant's per-test pass/fail and completed/failed counts read the same
     * before and after (Requirement 3). The destination must be a run the participant is
     * not already enrolled in (Requirement 4).
     */
    @PostMapping("/courseruns/{id}/enrollments/move")
    @Transactional
    public String moveToRun(@PathVariable String slug,
                            @PathVariable Long id,
                            @RequestParam("enrollment_id") Long enrollmentId,
                            @RequestParam("target_run_id") Long targetRunId,
                            @AuthenticationPrincipal UserDetails principal,
                            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        String denied = denyEnrollmentChange(ctx, slug, id, redirectAttributes);
        if (denied != null) return denied;

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRun target = courseRunRepository.findWithCourseById(targetRunId)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (courseRunEnrollmentRepository.findByUserAndCourseRun(enrollment.getUser(), target).isEmpty()) {
            enrollment.setCourseRun(target);
            courseRunEnrollmentRepository.save(enrollment);
        }
        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + enrollment.getUser().getUsername() + " to " + target.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments";
    }

    /**
     * The course participants enrolled in {@code run}, as {@link CourseUser}s carrying
     * each participant's pace. A genuinely-enrolled user with no course-user record
     * (e.g. a staff member) is represented by a transient row with the default pace so
     * they still appear — this spec excludes no one from a run's roster.
     */
    private List<CourseUser> enrolledParticipants(CourseRun run, Course course) {
        Map<Long, CourseUser> byUserId = new HashMap<>();
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
            byUserId.put(cu.getUser().getId(), cu);
        }
        List<CourseUser> result = new ArrayList<>();
        for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByCourseRunWithUser(run)) {
            CourseUser cu = byUserId.get(e.getUser().getId());
            if (cu == null) {
                cu = new CourseUser();
                cu.setUser(e.getUser());
                cu.setCourse(course);
                cu.setPace("normal");
            }
            result.add(cu);
        }
        return result;
    }

    // =========================================================================
    // Test date creation
    // =========================================================================

    @GetMapping("/courseruns/{id}/create-test-dates")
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
        writer.println("Name,Email,Test,Registered At,Score");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");
        for (TestRegistration reg : registrations) {
            Double score = testResultRepository.findByTestRegistration(reg)
                    .map(TestResult::getScore)
                    .orElse(null);
            writer.printf("%s,%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    reg.getRegisteredAt().format(fmt),
                    score == null ? "" : score.toString());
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

        // Course tests (for the change-test / add-participant selects) and course
        // participants (for the add-participant select).
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);

        // Each row's change-test select defaults to that participant's next
        // not-yet-passed test; null when they have passed every test.
        Map<Long, Long> nextTestByRegistrationId = new HashMap<>();
        for (TestRegistration reg : registrations) {
            Test next = nextNotYetPassedTest(reg.getUser(), course, tests);
            nextTestByRegistrationId.put(reg.getId(), next == null ? null : next.getId());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("tests", tests);
        model.addAttribute("participants", participants);
        model.addAttribute("nextTestByRegistrationId", nextTestByRegistrationId);
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    /**
     * A participant's next not-yet-passed test in {@code course}: the lowest-numbered
     * test for which they have no recorded passing result (a result that was attended
     * and graded as passed). Failed, missed, ungraded and merely-registered tests do
     * not count as passed. Returns {@code null} when they have passed every test.
     */
    private Test nextNotYetPassedTest(User participant, Course course, List<Test> tests) {
        Set<Long> passedTestIds = new HashSet<>();
        for (TestRegistration tr : testRegistrationRepository.findByUserAndCourseId(participant, course.getId())) {
            TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (r != null && r.isAttended() && Boolean.TRUE.equals(r.getPassed())) {
                passedTestIds.add(tr.getTest().getId());
            }
        }
        for (Test t : tests) {
            if (!passedTestIds.contains(t.getId())) return t;
        }
        return null;
    }

    /**
     * The test a correction targets: the explicitly chosen test when {@code testIdStr}
     * names one, otherwise the participant's next not-yet-passed test (which may be
     * {@code null} if they have passed every test).
     */
    private Test resolveTargetTest(String testIdStr, User participant, Course course, List<Test> tests) {
        if (testIdStr != null && !testIdStr.isBlank()) {
            return testRepository.findById(Long.valueOf(testIdStr.trim()))
                    .filter(t -> t.getCourse().getId().equals(course.getId()))
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        }
        return nextNotYetPassedTest(participant, course, tests);
    }

    /**
     * Registers a course participant who showed up but was not registered for the
     * chosen test on this test date (a walk-in). The new registration carries no
     * result — attendance, score and pass/fail are all unset. Never touches a grade,
     * and is not gated by the registration deadline or the test date having passed.
     */
    @PostMapping("/test-dates/{id}/results/add-participant")
    @Transactional
    public String addWalkIn(@PathVariable String slug,
                            @PathVariable Long id,
                            @RequestParam("course_user_id") Long courseUserId,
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

        CourseUser cu = courseUserRepository.findById(courseUserId)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        User participant = cu.getUser();

        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Test test = resolveTargetTest(testIdStr, participant, course, tests);
        if (test == null) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Choose a test — " + participant.getUsername() + " has already passed every test.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        if (testRegistrationRepository.findByUserAndTestAndTestDate(participant, test, testDate).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already registered for " + test.getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        TestRegistration reg = new TestRegistration();
        reg.setUser(participant);
        reg.setTest(test);
        reg.setTestDate(testDate);
        testRegistrationRepository.save(reg);
        redirectAttributes.addFlashAttribute("successMessage",
                "Registered " + participant.getUsername() + " for " + test.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    /**
     * Changes which test an existing registration on this date is for, leaving it on
     * the same test date and leaving any already-recorded score, pass/fail, attendance
     * and note intact. Not gated by the registration deadline or the date having passed.
     */
    @PostMapping("/test-dates/{id}/results/change-test")
    @Transactional
    public String changeRegistrationTest(@PathVariable String slug,
                                         @PathVariable Long id,
                                         @RequestParam("registration_id") Long registrationId,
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

        TestRegistration reg = testRegistrationRepository.findWithTestDateById(registrationId)
                .filter(r -> r.getTestDate().getId().equals(testDate.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        User participant = reg.getUser();

        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Test target = resolveTargetTest(testIdStr, participant, course, tests);
        if (target == null) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Choose a test — " + participant.getUsername() + " has already passed every test.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        var existing = testRegistrationRepository.findByUserAndTestAndTestDate(participant, target, testDate);
        if (existing.isPresent() && !existing.get().getId().equals(reg.getId())) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already registered for " + target.getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        reg.setTest(target);
        testRegistrationRepository.save(reg);
        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + participant.getUsername() + "'s registration to " + target.getTitle() + ".");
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
        boolean hadInvalidScore = false;
        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            if (attendedStr == null) continue;

            // Score is a percentage in the range 0-100. Reject anything else and
            // leave the stored value unchanged rather than saving a bad score.
            String scoreStr = params.get(prefix + "score");
            Double score = null;
            if (scoreStr != null && !scoreStr.isBlank()) {
                try {
                    double value = Double.parseDouble(scoreStr.trim());
                    if (value < 0 || value > 100) {
                        hadInvalidScore = true;
                        continue;
                    }
                    score = value;
                } catch (NumberFormatException e) {
                    hadInvalidScore = true;
                    continue;
                }
            }

            TestResult result = testResultRepository.findByTestRegistration(reg)
                    .orElse(new TestResult());
            result.setTestRegistration(reg);
            result.setAttended("on".equals(attendedStr) || "true".equals(attendedStr));
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);
            result.setScore(score);

            String passedStr = params.get(prefix + "passed");
            if (passedStr != null && !passedStr.isBlank()) {
                result.setPassed("true".equals(passedStr) || "on".equals(passedStr));
            }

            String notes = params.get(prefix + "notes");
            result.setNotes(notes);

            testResultRepository.save(result);
        }

        if (hadInvalidScore) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Score must be a percentage between 0 and 100. Those rows were not saved.");
        } else {
            redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        }
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
