package de.pacer.controller;

import de.pacer.domain.*;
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
import org.springframework.validation.BindingResult;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.mvc.support.RedirectAttributes;

import java.io.PrintWriter;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.util.*;
import java.util.regex.Pattern;

@Controller
@RequestMapping("/courses/{slug}/instructor")
public class InstructorController {

    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");
    private static final List<String> STUDY_PROGRAMS = List.of("BIF", "BWI");
    private static final List<String> COURSE_LEVELS = List.of("PRO-1", "PRO-2");
    private static final List<String> STATUSES = List.of("active", "completed", "demo");

    private final CourseRepository courseRepository;
    private final CourseUserRepository courseUserRepository;
    private final CourseAccessRequestRepository accessRequestRepository;
    private final de.pacer.repository.UnitRepository unitRepository;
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
                                de.pacer.repository.UnitRepository unitRepository,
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

    /**
     * Collects all candidate instructors for a course: staff users + course instructors.
     */
    private List<User> collectInstructorCandidates(Course course) {
        Set<User> candidates = new LinkedHashSet<>();

        // Add instructor of the course (from course_users where isInstructor=true)
        List<CourseUser> courseInstructors = courseUserRepository.findInstructorsByCourse(course);
        for (CourseUser ci : courseInstructors) {
            candidates.add(ci.getUser());
        }

        // Add all staff users
        List<User> staffUsers = userRepository.findAll();
        for (User u : staffUsers) {
            if (u.isStaff()) {
                candidates.add(u);
            }
        }

        return new ArrayList<>(candidates);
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
    // Course runs – list
    // =========================================================================

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @AuthenticationPrincipal UserDetails principal,
                                 @RequestParam(required = false) String status,
                                 @RequestParam(required = false, defaultValue = "all") String scope,
                                 @RequestParam(required = false, defaultValue = "default") String view,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs;

        boolean filterByStatus = status != null && !status.isEmpty() && !status.equalsIgnoreCase("all");
        boolean myRunsOnly = "my".equalsIgnoreCase(scope);
        User instructorFilter = myRunsOnly ? user : null;
        boolean needsReviewView = "needs-review".equalsIgnoreCase(view);

        if (needsReviewView) {
            runs = courseRunRepository.findByCourseWithIdentityOrder(course);
            runs.removeIf(r -> !(r.getSemester() == null || r.getStudyProgram() == null
                    || r.getCourseLevel() == null || r.getInstructor() == null));
        } else if (filterByStatus && myRunsOnly) {
            runs = courseRunRepository.findByCourseAndStatusAndInstructor(course, status.toLowerCase(), instructorFilter);
        } else if (filterByStatus) {
            runs = courseRunRepository.findByCourseAndStatus(course, status.toLowerCase());
        } else if (myRunsOnly) {
            runs = courseRunRepository.findByCourseAndInstructor(course, instructorFilter);
        } else {
            runs = courseRunRepository.findByCourseWithIdentityOrder(course);
        }

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            int tdCount = testDateRepository.findByCourseRunOrderByScheduledAt(run).size();
            testDateCounts.put(run.getId(), tdCount);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("currentUser", user);
        model.addAttribute("statusFilter", status != null ? status : "all");
        model.addAttribute("scopeFilter", scope);
        model.addAttribute("viewFilter", view);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course run – create form (GET)
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String courseRunCreateForm(@PathVariable String slug,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setStatus("active");

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("studyPrograms", STUDY_PROGRAMS);
        model.addAttribute("courseLevels", COURSE_LEVELS);
        model.addAttribute("statuses", STATUSES);
        model.addAttribute("instructorCandidates", collectInstructorCandidates(course));
        model.addAttribute("currentUser", user);
        return "courses/course_run_create";
    }

    // =========================================================================
    // Course run – create form (POST)
    // =========================================================================

    @PostMapping("/courseruns/new")
    public String courseRunCreate(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false, defaultValue = "") String study_program,
                                  @RequestParam(required = false, defaultValue = "") String course_level,
                                  @RequestParam(required = false, defaultValue = "") String instructor,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam String start_date,
                                  @RequestParam String end_date,
                                  @RequestParam(defaultValue = "12") int weeks,
                                  @RequestParam(required = false, defaultValue = "[]") String excluded_weeks,
                                  @RequestParam(defaultValue = "6") int test_date_count,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Validate semester format unless status is demo
        if (!"demo".equalsIgnoreCase(status) && (semester == null || semester.isEmpty())) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Semester must look like 2026-WS or 2026-SS.");
            repopulateCreateForm(redirectAttributes, title, semester, study_program, course_level,
                    instructor, status, start_date, end_date, weeks, excluded_weeks, test_date_count);
            return "redirect:/courses/" + slug + "/instructor/courseruns/new";
        }

        if (!"demo".equalsIgnoreCase(status) && semester != null && !semester.isEmpty()) {
            if (!SEMESTER_PATTERN.matcher(semester).matches()) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "Semester must look like 2026-WS or 2026-SS.");
                repopulateCreateForm(redirectAttributes, title, semester, study_program, course_level,
                        instructor, status, start_date, end_date, weeks, excluded_weeks, test_date_count);
                return "redirect:/courses/" + slug + "/instructor/courseruns/new";
            }
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(semester != null && !semester.isEmpty() ? semester : null);
        run.setStudyProgram(study_program != null && !study_program.isEmpty() ? study_program : null);
        run.setCourseLevel(course_level != null && !course_level.isEmpty() ? course_level : null);
        run.setStatus(status.toLowerCase());
        run.setStartDate(LocalDate.parse(start_date));
        run.setEndDate(LocalDate.parse(end_date));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excluded_weeks != null && !excluded_weeks.isEmpty() ? excluded_weeks : "[]");
        run.setTestDateCount(test_date_count);

        if (instructor != null && !instructor.isEmpty()) {
            userRepository.findByUsername(instructor).ifPresent(run::setInstructor);
        }

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    private void repopulateCreateForm(RedirectAttributes ra, String title, String semester,
            String study_program, String course_level, String instructorUsername, String status,
            String startDateStr, String endDateStr, int weeks, String excludedWeeks, int testDateCount) {
        ra.addFlashAttribute("title", title);
        ra.addFlashAttribute("semesterInput", semester);
        ra.addFlashAttribute("studyProgramInput", study_program);
        ra.addFlashAttribute("courseLevelInput", course_level);
        ra.addFlashAttribute("selectedInstructorUsername", instructorUsername);
        ra.addFlashAttribute("statusInput", status);
        ra.addFlashAttribute("startDateInput", startDateStr);
        ra.addFlashAttribute("endDateInput", endDateStr);
        ra.addFlashAttribute("weeksInput", weeks);
        ra.addFlashAttribute("excludedWeeksInput", excludedWeeks);
        ra.addFlashAttribute("testDateCountInput", testDateCount);

    }

    // =========================================================================
    // Course run – edit form (GET)
    // =========================================================================

    @GetMapping("/courseruns/{id}/edit")
    public String courseRunEditForm(@PathVariable String slug,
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
        model.addAttribute("studyPrograms", STUDY_PROGRAMS);
        model.addAttribute("courseLevels", COURSE_LEVELS);
        model.addAttribute("statuses", STATUSES);
        model.addAttribute("instructorCandidates", collectInstructorCandidates(course));
        model.addAttribute("currentUser", user);
        return "courses/course_run_edit";
    }

    // =========================================================================
    // Course run – edit form (POST)
    // =========================================================================

    @PostMapping("/courseruns/{id}/edit")
    public String courseRunEdit(@PathVariable String slug,
                                @PathVariable Long id,
                                @RequestParam String title,
                                @RequestParam(required = false) String semester,
                                @RequestParam(required = false, defaultValue = "") String study_program,
                                @RequestParam(required = false, defaultValue = "") String course_level,
                                @RequestParam(required = false, defaultValue = "") String instructor,
                                @RequestParam(defaultValue = "active") String status,
                                @RequestParam String start_date,
                                @RequestParam String end_date,
                                @RequestParam(defaultValue = "12") int weeks,
                                @RequestParam(required = false, defaultValue = "[]") String excluded_weeks,
                                @RequestParam(defaultValue = "6") int test_date_count,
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

        // Validate semester format unless status is demo
        if (!"demo".equalsIgnoreCase(status) && (semester == null || semester.isEmpty())) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Semester must look like 2026-WS or 2026-SS.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit";
        }

        if (!"demo".equalsIgnoreCase(status) && semester != null && !semester.isEmpty()) {
            if (!SEMESTER_PATTERN.matcher(semester).matches()) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "Semester must look like 2026-WS or 2026-SS.");
                return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit";
            }
        }

        run.setTitle(title);
        run.setSemester(semester != null && !semester.isEmpty() ? semester : null);
        run.setStudyProgram(study_program != null && !study_program.isEmpty() ? study_program : null);
        run.setCourseLevel(course_level != null && !course_level.isEmpty() ? course_level : null);
        run.setStatus(status.toLowerCase());
        run.setStartDate(LocalDate.parse(start_date));
        run.setEndDate(LocalDate.parse(end_date));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excluded_weeks != null && !excluded_weeks.isEmpty() ? excluded_weeks : "[]");
        run.setTestDateCount(test_date_count);

        if (instructor != null && !instructor.isEmpty()) {
            userRepository.findByUsername(instructor).ifPresent(run::setInstructor);
        }

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course run – schedule (relocated under courseruns/ endpoint)
    // =========================================================================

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

        List<de.pacer.domain.Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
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
    // Test date creation form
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
                                  @RequestParam String first_date,
                                  @RequestParam String first_time,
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

        LocalDate date = LocalDate.parse(first_date);
        LocalTime time = LocalTime.parse(first_time);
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
                testDateRepository.save(td);
                created.add(td);
                generated++;
            }
            current = current.plusWeeks(intervalWeeks);
        }

        redirectAttributes.addFlashAttribute("successMessage",
                "Created " + created.size() + " test dates.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Test results recording – moved under courseruns/ endpoint
    // =========================================================================

    @GetMapping("/courseruns/{id}/record-results")
    public String recordTestResultsForm(@PathVariable String slug,
                                        @PathVariable Long id,
                                        @RequestParam Long testDateId,
                                        @AuthenticationPrincipal UserDetails principal,
                                        Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(testDateId)
                .filter(td -> td.getCourseRun().getId().equals(id))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", testDate.getCourseRun());
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    @PostMapping("/courseruns/{id}/record-results")
    public String recordTestResults(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @RequestParam Long testDateId,
                                    @RequestParam Map<String, String> params,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(testDateId)
                .filter(td -> td.getCourseRun().getId().equals(id))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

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
            Double percentageValue = null;
            if (percentageStr != null && !percentageStr.isBlank()) {
                try {
                    double parsed = Double.parseDouble(percentageStr.trim());
                    if (parsed >= 0 && parsed <= 100) {
                        percentageValue = parsed;
                    } else {
                        redirectAttributes.addFlashAttribute("errorMessage",
                                "Score must be between 0 and 100 (got {}).".formatted(parsed));
                    }
                } catch (NumberFormatException ignored) {}
            }
            if (percentageValue != null) {
                result.setPercentage(percentageValue);
            } else if (percentageStr != null && !percentageStr.isBlank()) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "Score was not a valid number or outside 0-100 range.");
            }

            String passedStr = params.get(prefix + "passed");
            if (passedStr != null && !passedStr.isBlank()) {
                result.setPassed("true".equals(passedStr) || "on".equals(passedStr));
            }

            String notes = params.get(prefix + "notes");
            result.setNotes(notes);

            testResultRepository.save(result);
        }

        redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/schedule";
    }

} // end InstructorController
