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
import java.util.stream.Collectors;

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

    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");
    private static final String SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS.";
    private static final String ENROLLMENT_PERMISSION_MESSAGE = "Only instructors can change enrollments.";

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

    /**
     * Gate for the course-run pages a participant may view but not act on:
     * anyone with access to the course may see them, while the mutating
     * controls stay instructor-only (R11).
     */
    private void requireCourseAccess(CourseContext ctx) {
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
        }
    }

    /**
     * Refuses an enrollment-changing attempt by a non-instructor with the
     * on-page permission message. Returns a redirect view name when refused,
     * or null when the user may proceed.
     */
    private String requireEnrollmentRights(CourseContext ctx, String slug, Long runId,
                                           RedirectAttributes redirectAttributes) {
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", ENROLLMENT_PERMISSION_MESSAGE);
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/enrollments/";
        }
        return null;
    }

    /**
     * The instructor menu's per-run entries: each Active run the signed-in user is
     * the assigned instructor of, in start-date order. Empty for anyone who is not
     * an instructor of this course. Added to every page this controller renders.
     */
    @ModelAttribute("instructorRuns")
    public List<CourseRun> instructorRuns(@PathVariable String slug,
                                          @AuthenticationPrincipal UserDetails principal) {
        User user = resolveUser(principal);
        Course course = courseRepository.findBySlug(slug).orElse(null);
        if (course == null) return List.of();
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) return List.of();
        return courseRunRepository.findByCourseAndInstructorAndStatusOrderByStartDate(course, user, "active");
    }

    // -------------------------------------------------------------------------
    // Course-run helpers
    // -------------------------------------------------------------------------

    /** Semester format rule: enforced for every status except Demo (R14). */
    private boolean semesterInvalid(String semester, String status) {
        if ("demo".equals(status)) {
            return false;
        }
        return semester != null && !semester.isBlank() && !SEMESTER_PATTERN.matcher(semester).matches();
    }

    /** Candidate instructors: every staff user together with every course instructor (R13). */
    private List<User> instructorCandidates(Course course, CourseRun run) {
        Map<Long, User> byId = new LinkedHashMap<>();
        for (User u : userRepository.findStaffUsers()) {
            byId.put(u.getId(), u);
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            byId.put(cu.getUser().getId(), cu.getUser());
        }
        // The run's currently assigned instructor, if any, is always offered.
        if (run != null && run.getInstructor() != null) {
            byId.putIfAbsent(run.getInstructor().getId(), run.getInstructor());
        }
        List<User> candidates = new ArrayList<>(byId.values());
        candidates.sort(Comparator.comparing(User::getUsername));
        return candidates;
    }

    private String blankToNull(String s) {
        return (s == null || s.isBlank()) ? null : s.trim();
    }

    /** "[2, 5]" -> "2, 5" for the form field. */
    private String formatExcludedWeeks(String json) {
        if (json == null || json.isBlank() || "[]".equals(json.trim())) {
            return "";
        }
        return json.trim().replace("[", "").replace("]", "").replace("\"", "").trim();
    }

    /** "2, 5" -> "[2, 5]" for storage (a JSON array string). */
    private String parseExcludedWeeks(String raw) {
        if (raw == null || raw.isBlank()) {
            return "[]";
        }
        List<String> nums = new ArrayList<>();
        for (String s : raw.split(",")) {
            String t = s.trim();
            if (!t.isEmpty()) {
                nums.add(t);
            }
        }
        return nums.isEmpty() ? "[]" : "[" + String.join(", ", nums) + "]";
    }

    /** Populates the create/edit form model (defaults from the run, if any). */
    private void populateRunForm(Model model, Course course, CourseContext ctx, User user, CourseRun run) {
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("currentUser", user);
        model.addAttribute("run", run);
        model.addAttribute("instructors", instructorCandidates(course, run));
        model.addAttribute("studyPrograms", List.of("BIF", "BWI"));
        model.addAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
        model.addAttribute("statuses", List.of("active", "completed", "demo"));

        model.addAttribute("formTitle", run != null ? run.getTitle() : "");
        model.addAttribute("formSemester", run != null ? run.getSemester() : "");
        model.addAttribute("formStudyProgram", run != null ? run.getStudyProgram() : "");
        model.addAttribute("formCourseLevel", run != null ? run.getCourseLevel() : "");
        model.addAttribute("formInstructor", run != null && run.getInstructor() != null ? run.getInstructor().getId() : null);
        model.addAttribute("formStatus", run != null ? run.getStatus() : "active");
        model.addAttribute("formStartDate", run != null ? run.getStartDate().toString() : "");
        model.addAttribute("formEndDate", run != null ? run.getEndDate().toString() : "");
        model.addAttribute("formWeeks", run != null ? run.getWeeks() : 12);
        model.addAttribute("formExcludedWeeks", run != null ? formatExcludedWeeks(run.getExcludedWeeks()) : "");
        model.addAttribute("formTestDateCount", run != null ? run.getTestDateCount() : 6);

        String action = run != null
                ? "/courses/" + course.getSlug() + "/instructor/courseruns/" + run.getId() + "/edit/"
                : "/courses/" + course.getSlug() + "/instructor/courseruns/new/";
        model.addAttribute("formAction", action);
    }

    private void applyRunForm(CourseRun run, Course course, String title, String semester,
                              String studyProgram, String courseLevel, Long instructorId,
                              String status, String startDate, String endDate,
                              int weeks, String excludedWeeks, int testDateCount) {
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(blankToNull(semester));
        run.setStudyProgram(blankToNull(studyProgram));
        run.setCourseLevel(blankToNull(courseLevel));
        run.setInstructor(instructorId != null ? userRepository.findById(instructorId).orElse(null) : null);
        run.setStatus(status);
        if (startDate != null && !startDate.isBlank()) {
            run.setStartDate(LocalDate.parse(startDate));
        }
        if (endDate != null && !endDate.isBlank()) {
            run.setEndDate(LocalDate.parse(endDate));
        }
        run.setWeeks(weeks);
        run.setExcludedWeeks(parseExcludedWeeks(excludedWeeks));
        run.setTestDateCount(testDateCount);
    }

    private CourseRun resolveRun(Course course, Long id) {
        return courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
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
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed,Tests Failed");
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

    // -------------------------------------------------------------------------
    // Student detail (read-only)
    // -------------------------------------------------------------------------

    @GetMapping({"/participants/{id}", "/participants/{id}/"})
    public String participantDetail(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        User student = userRepository.findById(id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        if (student.isStaff()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        // The page is for a participant of this course: someone who is a course
        // participant, or has been enrolled in one of the course's runs.
        boolean connected = courseUserRepository.findByUserAndCourse(student, course)
                .map(CourseUser::isParticipant).orElse(false)
                || !courseRunEnrollmentRepository.findByUserAndCourseId(student, course.getId()).isEmpty();
        if (!connected) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }

        ProgressService.StudentDetail detail = progressService.getStudentDetail(course, student);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("detail", detail);
        model.addAttribute("currentUser", user);
        return "courses/student_detail";
    }

    // =========================================================================
    // Course runs
    // =========================================================================

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(defaultValue = "all") String status,
                                 @RequestParam(defaultValue = "all") String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs = new ArrayList<>(courseRunRepository.findByCourseWithInstructor(course));

        if (!"all".equals(status)) {
            runs.removeIf(r -> !status.equals(r.getStatus()));
        }
        if ("my".equals(scope)) {
            runs.removeIf(r -> r.getInstructor() == null || !r.getInstructor().getId().equals(user.getId()));
        }

        // Semester descending (newest first; unset sorts last), then study
        // program ascending, then course level ascending.
        runs.sort(Comparator
                .comparing((CourseRun r) -> r.getSemester(), Comparator.nullsLast(Comparator.reverseOrder()))
                .thenComparing(r -> r.getStudyProgram(), Comparator.nullsFirst(Comparator.naturalOrder()))
                .thenComparing(r -> r.getCourseLevel(), Comparator.nullsFirst(Comparator.naturalOrder())));

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Long> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            // Staff-role users and Demo-run enrollments contribute to no Enrolled count.
            long count = "demo".equals(run.getStatus())
                    ? 0
                    : courseRunEnrollmentRepository.countNonStaffByCourseRun(run);
            enrollmentCounts.put(run.getId(), count);
            testDateCounts.put(run.getId(), (long) testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("filterStatus", status);
        model.addAttribute("filterScope", scope);
        model.addAttribute("currentUser", user);
        return "courses/course_run_list";
    }

    // =========================================================================
    // Course-run create / edit forms
    // =========================================================================

    @GetMapping("/courseruns/new/")
    public String createCourseRunForm(@PathVariable String slug,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireCourseAccess(ctx);

        populateRunForm(model, course, ctx, user, null);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/new/")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String study_program,
                                  @RequestParam(required = false) String course_level,
                                  @RequestParam(required = false) Long instructor,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam(required = false) String start_date,
                                  @RequestParam(required = false) String end_date,
                                  @RequestParam(defaultValue = "12") int weeks,
                                  @RequestParam(required = false) String excluded_weeks,
                                  @RequestParam(defaultValue = "6") int test_date_count,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", ENROLLMENT_PERMISSION_MESSAGE);
            return "redirect:/courses/" + slug + "/instructor/courseruns/new/";
        }

        if (semesterInvalid(semester, status)) {
            populateRunForm(model, course, ctx, user, null);
            model.addAttribute("errorMessage", SEMESTER_ERROR);
            addSubmittedFormValues(model, title, semester, study_program, course_level,
                    instructor, status, start_date, end_date, weeks, excluded_weeks, test_date_count);
            return "courses/course_run_form";
        }

        CourseRun run = new CourseRun();
        applyRunForm(run, course, title, semester, study_program, course_level, instructor,
                status, start_date, end_date, weeks, excluded_weeks, test_date_count);
        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    @GetMapping("/courseruns/{id}/edit/")
    public String editCourseRunForm(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireCourseAccess(ctx);

        CourseRun run = resolveRun(course, id);
        populateRunForm(model, course, ctx, user, run);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/{id}/edit/")
    public String editCourseRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @RequestParam String title,
                                @RequestParam(required = false) String semester,
                                @RequestParam(required = false) String study_program,
                                @RequestParam(required = false) String course_level,
                                @RequestParam(required = false) Long instructor,
                                @RequestParam(defaultValue = "active") String status,
                                @RequestParam(required = false) String start_date,
                                @RequestParam(required = false) String end_date,
                                @RequestParam(defaultValue = "12") int weeks,
                                @RequestParam(required = false) String excluded_weeks,
                                @RequestParam(defaultValue = "6") int test_date_count,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", ENROLLMENT_PERMISSION_MESSAGE);
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit/";
        }

        CourseRun run = resolveRun(course, id);

        if (semesterInvalid(semester, status)) {
            populateRunForm(model, course, ctx, user, run);
            model.addAttribute("errorMessage", SEMESTER_ERROR);
            addSubmittedFormValues(model, title, semester, study_program, course_level,
                    instructor, status, start_date, end_date, weeks, excluded_weeks, test_date_count);
            return "courses/course_run_form";
        }

        applyRunForm(run, course, title, semester, study_program, course_level, instructor,
                status, start_date, end_date, weeks, excluded_weeks, test_date_count);
        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    private void addSubmittedFormValues(Model model, String title, String semester,
                                        String studyProgram, String courseLevel, Long instructor,
                                        String status, String startDate, String endDate,
                                        int weeks, String excludedWeeks, int testDateCount) {
        model.addAttribute("formTitle", title);
        model.addAttribute("formSemester", semester);
        model.addAttribute("formStudyProgram", studyProgram);
        model.addAttribute("formCourseLevel", courseLevel);
        model.addAttribute("formInstructor", instructor);
        model.addAttribute("formStatus", status);
        model.addAttribute("formStartDate", startDate);
        model.addAttribute("formEndDate", endDate);
        model.addAttribute("formWeeks", weeks);
        model.addAttribute("formExcludedWeeks", excludedWeeks);
        model.addAttribute("formTestDateCount", testDateCount);
    }

    // =========================================================================
    // Course-run test-dates page and schedule
    // =========================================================================

    @GetMapping("/courseruns/{id}/testdates/")
    public String courseRunTestDates(@PathVariable String slug,
                                     @PathVariable Long id,
                                     @AuthenticationPrincipal UserDetails principal,
                                     Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = resolveRun(course, id);
        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        Map<Long, Integer> registrationCounts = new HashMap<>();
        for (TestDate td : testDates) {
            registrationCounts.put(td.getId(), testRegistrationRepository.findByTestDateWithDetails(td).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("testDates", testDates);
        model.addAttribute("registrationCounts", registrationCounts);
        model.addAttribute("currentUser", user);
        return "courses/course_run_testdates";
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

        CourseRun run = resolveRun(course, id);

        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("units", units);
        model.addAttribute("testDates", testDates);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("currentUser", user);
        return "courses/course_run_schedule";
    }

    // =========================================================================
    // Course-run overview
    // =========================================================================

    @GetMapping("/courseruns/{id}/overview/")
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

        CourseRun run = resolveRun(course, id);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        ProgressService.CourseRunOverview overview = progressService.getCourseRunOverview(course, enrollments);
        List<ProgressService.CourseRunParticipantRow> rows = overview.rows();

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"course-run-" + id + "-overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed,Test Failures,Open Failures,Days Since Last Attended,Registered Ahead,Status");
            for (ProgressService.CourseRunParticipantRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%d,%d,%s,%s,%s%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed(), row.testsFailed(),
                        row.openFailures(),
                        row.daysSinceLastAttended() != null ? row.daysSinceLastAttended() : "",
                        row.registeredAhead() ? "yes" : "no",
                        row.status().label());
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("rows", rows);
        model.addAttribute("nextTestSummary", overview.nextTestSummary());
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
    }

    // =========================================================================
    // Course-run enrollments
    // =========================================================================

    @GetMapping("/courseruns/{id}/enrollments/")
    public String courseRunEnrollments(@PathVariable String slug,
                                       @PathVariable Long id,
                                       @AuthenticationPrincipal UserDetails principal,
                                       Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireCourseAccess(ctx);

        CourseRun run = resolveRun(course, id);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment e : enrollments) {
            enrolledUserIds.add(e.getUser().getId());
        }
        List<CourseUser> candidates = courseUserRepository.findParticipantsByCourse(course).stream()
                .filter(cu -> !enrolledUserIds.contains(cu.getUser().getId()))
                .toList();

        // Move destinations per enrollment: the course's other runs this participant
        // is not already enrolled in (never the run they are being moved from).
        List<CourseRun> allRuns = courseRunRepository.findByCourseOrderByStartDate(course);
        Map<Long, List<CourseRun>> moveCandidatesByEnrollmentId = new HashMap<>();
        for (CourseRunEnrollment e : enrollments) {
            Set<Long> userRunIds = courseRunEnrollmentRepository.findByUserAndCourseId(e.getUser(), course.getId())
                    .stream()
                    .map(x -> x.getCourseRun().getId())
                    .collect(Collectors.toSet());
            List<CourseRun> moveCandidates = allRuns.stream()
                    .filter(r -> !r.getId().equals(run.getId()))
                    .filter(r -> !userRunIds.contains(r.getId()))
                    .toList();
            moveCandidatesByEnrollmentId.put(e.getId(), moveCandidates);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("candidates", candidates);
        model.addAttribute("moveCandidatesByEnrollmentId", moveCandidatesByEnrollmentId);
        model.addAttribute("currentUser", user);
        return "courses/course_run_enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments/")
    public String enrollInCourseRun(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @RequestParam(name = "course_user_id") Long courseUserId,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        String denied = requireEnrollmentRights(ctx, slug, id, redirectAttributes);
        if (denied != null) return denied;

        CourseRun run = resolveRun(course, id);
        CourseUser cu = courseUserRepository.findByIdWithUser(courseUserId)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (courseRunEnrollmentRepository.findByUserAndCourseRun(cu.getUser(), run).isEmpty()) {
            long count = courseRunEnrollmentRepository.countByCourseRun(run);
            CourseRunEnrollment enrollment = new CourseRunEnrollment();
            enrollment.setUser(cu.getUser());
            enrollment.setCourseRun(run);
            enrollment.setSequence((int) count + 1);
            courseRunEnrollmentRepository.save(enrollment);
            redirectAttributes.addFlashAttribute("successMessage",
                    "Enrolled " + cu.getUser().getUsername() + " in " + run.getTitle() + ".");
        } else {
            redirectAttributes.addFlashAttribute("infoMessage", "Already enrolled.");
        }
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    @PostMapping("/courseruns/{id}/enrollments/{enrollmentId}/remove/")
    public String removeFromCourseRun(@PathVariable String slug,
                                      @PathVariable Long id,
                                      @PathVariable Long enrollmentId,
                                      @AuthenticationPrincipal UserDetails principal,
                                      RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        String denied = requireEnrollmentRights(ctx, slug, id, redirectAttributes);
        if (denied != null) return denied;

        CourseRun run = resolveRun(course, id);
        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findByIdWithUserAndCourseRun(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        String username = enrollment.getUser().getUsername();
        courseRunEnrollmentRepository.delete(enrollment);
        redirectAttributes.addFlashAttribute("successMessage",
                "Removed " + username + " from " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    @PostMapping("/courseruns/{id}/enrollments/{enrollmentId}/move/")
    @Transactional
    public String moveParticipant(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @PathVariable Long enrollmentId,
                                  @RequestParam(name = "target_run_id") Long targetRunId,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        String denied = requireEnrollmentRights(ctx, slug, id, redirectAttributes);
        if (denied != null) return denied;

        CourseRun sourceRun = resolveRun(course, id);
        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findByIdWithUserAndCourseRun(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(sourceRun.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRun targetRun = resolveRun(course, targetRunId);
        if (targetRun.getId().equals(sourceRun.getId())) {
            redirectAttributes.addFlashAttribute("errorMessage", "Cannot move to the same course run.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(enrollment.getUser(), targetRun).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage", "Participant is already enrolled in that run.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        // Moving only changes the enrollment; every recorded test registration and
        // result is left untouched, so progress reads the same before and after.
        String username = enrollment.getUser().getUsername();
        String targetTitle = targetRun.getTitle();
        courseRunEnrollmentRepository.delete(enrollment);
        long count = courseRunEnrollmentRepository.countByCourseRun(targetRun);
        CourseRunEnrollment newEnrollment = new CourseRunEnrollment();
        newEnrollment.setUser(enrollment.getUser());
        newEnrollment.setCourseRun(targetRun);
        newEnrollment.setSequence((int) count + 1);
        courseRunEnrollmentRepository.save(newEnrollment);
        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + username + " to " + targetTitle + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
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

        CourseRun run = resolveRun(course, id);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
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
                                  @RequestParam(required = false) String skipDates,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = resolveRun(course, id);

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
            Double percentage = null;
            var result = testResultRepository.findByTestRegistration(reg);
            if (result.isPresent()) {
                percentage = result.get().getPercentage();
            }
            writer.printf("%s,%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    reg.getRegisteredAt().format(fmt),
                    percentage == null ? "" : percentage);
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

        // Everything the instructor can register a participant for on this date:
        // the course's tests (for the add and change-test controls) and the
        // course's participants (for the add-participant control).
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);

        // Per-user default for the test selects: the participant's next
        // not-yet-passed test. Also covers users already listed on this date who
        // are no longer participants.
        Map<Long, Long> nextTestIdByUserId = new HashMap<>();
        for (CourseUser cu : participants) {
            Test next = progressService.nextNotYetPassedTest(cu.getUser(), course);
            if (next != null) nextTestIdByUserId.put(cu.getUser().getId(), next.getId());
        }
        for (TestRegistration reg : registrations) {
            Long userId = reg.getUser().getId();
            if (!nextTestIdByUserId.containsKey(userId)) {
                Test next = progressService.nextNotYetPassedTest(reg.getUser(), course);
                if (next != null) nextTestIdByUserId.put(userId, next.getId());
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("tests", tests);
        model.addAttribute("participants", participants);
        model.addAttribute("nextTestIdByUserId", nextTestIdByUserId);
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

        List<String> scoreErrors = new ArrayList<>();
        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);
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

            String percentageStr = params.get(prefix + "percentage");
            if (percentageStr != null && !percentageStr.isBlank()) {
                try {
                    double percentage = Double.parseDouble(percentageStr.trim());
                    if (percentage < 0 || percentage > 100) {
                        scoreErrors.add(reg.getUser().getDisplayName());
                    } else {
                        result.setPercentage(percentage);
                    }
                } catch (NumberFormatException e) {
                    scoreErrors.add(reg.getUser().getDisplayName());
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
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Score must be between 0 and 100. Not saved for: " + String.join(", ", scoreErrors));
        } else {
            redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        }
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    // =========================================================================
    // Test-date registration corrections (walk-ins, wrong-test fixes)
    // =========================================================================

    /**
     * Resolves the test for a registration correction. When the instructor left the
     * test control at its default (no explicit test chosen), the participant is
     * registered for / moved to their next not-yet-passed test (Requirement 4).
     */
    private Test resolveTestForCorrection(Course course, Long testId, User participant) {
        if (testId != null) {
            return testRepository.findById(testId)
                    .filter(t -> t.getCourse().getId().equals(course.getId()))
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        }
        return progressService.nextNotYetPassedTest(participant, course);
    }

    @PostMapping("/test-dates/{id}/add-registration")
    @Transactional
    public String addRegistration(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam(name = "participant_id") Long participantId,
                                  @RequestParam(name = "test_id", required = false) Long testId,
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
        CourseUser cu = courseUserRepository.findByUserAndCourse(participant, course).orElse(null);
        if (cu == null || !cu.isParticipant()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }

        Test test = resolveTestForCorrection(course, testId, participant);
        if (test == null) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "No next not-yet-passed test for " + participant.getUsername()
                            + "; choose a test explicitly.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        if (testRegistrationRepository.findByUserAndTestAndTestDate(participant, test, testDate).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already registered for " + test.getTitle()
                            + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        TestRegistration reg = new TestRegistration();
        reg.setUser(participant);
        reg.setTest(test);
        reg.setTestDate(testDate);
        reg.setRegisteredAt(LocalDateTime.now());
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                "Registered " + participant.getUsername() + " for " + test.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    @PostMapping("/test-dates/{id}/registrations/{regId}/change-test")
    @Transactional
    public String changeRegistrationTest(@PathVariable String slug,
                                         @PathVariable Long id,
                                         @PathVariable Long regId,
                                         @RequestParam(name = "test_id", required = false) Long testId,
                                         @AuthenticationPrincipal UserDetails principal,
                                         RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        TestRegistration reg = testRegistrationRepository.findWithTestDateById(regId)
                .filter(r -> r.getTestDate().getId().equals(testDate.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        Test test = resolveTestForCorrection(course, testId, reg.getUser());
        if (test == null) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "No next not-yet-passed test for " + reg.getUser().getUsername()
                            + "; choose a test explicitly.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        if (test.getId().equals(reg.getTest().getId())) {
            // Already for this test — nothing to change, but not an error.
            redirectAttributes.addFlashAttribute("infoMessage",
                    reg.getUser().getUsername() + " is already registered for " + test.getTitle() + ".");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        if (testRegistrationRepository.findByUserAndTestAndTestDate(reg.getUser(), test, testDate)
                .filter(other -> !other.getId().equals(reg.getId()))
                .isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    reg.getUser().getUsername() + " is already registered for " + test.getTitle()
                            + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        reg.setTest(test);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + reg.getUser().getUsername() + "'s registration to " + test.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
