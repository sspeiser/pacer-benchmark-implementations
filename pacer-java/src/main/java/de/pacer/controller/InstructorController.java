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
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.regex.Pattern;

@Controller
@RequestMapping("/courses/{slug}/instructor")
public class InstructorController {

    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");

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

    /** Escapes a CSV field by wrapping in quotes if it contains commas, quotes, or newlines. */
    private String escapeCsvField(String value) {
        if (value == null || value.isEmpty()) return "";
        if (value.contains(",") || value.contains("\"") || value.contains("\n")) {
            return "\"" + value.replace("\"", "\"\"") + "\"";
        }
        return value;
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
    // Course runs — list (spec 002)
    // =========================================================================

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(required = false) String status,
                                 @RequestParam(required = false) String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        String effectiveStatus = status != null && !status.isEmpty() ? status : "";
        String effectiveScope = scope != null && !scope.isEmpty() ? scope : "all";

        List<CourseRun> runs;
        if ("my".equals(effectiveScope) && user.getId() != null) {
            if (!effectiveStatus.isEmpty()) {
                runs = courseRunRepository.findByCourseAndStatusAndInstructorOrderedList(
                        course, effectiveStatus, user.getId());
            } else {
                runs = courseRunRepository.findByCourseAndInstructorOrderedList(course, user.getId());
            }
        } else {
            if (!effectiveStatus.isEmpty()) {
                runs = courseRunRepository.findByCourseAndStatusOrderedList(course, effectiveStatus);
            } else {
                runs = courseRunRepository.findAllByCourseWithInstructorOrdered(course);
            }
        }

        // Gather enrollment counts and test date counts per run
        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Long> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            testDateCounts.put(run.getId(), (long) testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("statusFilter", effectiveStatus.isEmpty() ? "all" : effectiveStatus.toLowerCase());
        model.addAttribute("scopeFilter", effectiveScope.isEmpty() ? "all" : effectiveScope.toLowerCase());
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course runs — create form (spec 002)
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String showCreateForm(@PathVariable String slug,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = new CourseRun();
        run.setCourse(course);

        // Check for flash attributes (form re-display on validation failure) 
        Object errorMessage = model.asMap().get("errorMessage");
        if (errorMessage != null) {
            String title = (String) model.asMap().get("formTitle");
            String sem = (String) model.asMap().get("formSemester");
            String sp = (String) model.asMap().get("formStudyProgram");
            String cl = (String) model.asMap().get("formCourseLevel");
            if (title != null) run.setTitle(title);
            if (sem != null && !sem.isEmpty()) run.setSemester(sem);
            else run.setSemester(""); // empty placeholder 
            if (sp != null) run.setStudyProgram(sp.isEmpty() ? null : sp);
            if (cl != null) run.setCourseLevel(cl.isEmpty() ? null : cl);
        }

        populateInstructorCandidates(model, course);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("currentUser", user);
        return "courses/courserun_form";
    }

    @PostMapping("/courseruns/new")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam("title") String title,
                                  @RequestParam(value = "semester", required = false) String semester,
                                  @RequestParam(value = "study_program", required = false) String studyProgram,
                                  @RequestParam(value = "course_level", required = false) String courseLevel,
                                  @RequestParam(value = "instructor", required = false) String instructor,
                                  @RequestParam(value = "status", defaultValue = "active") String status,
                                  @RequestParam("start_date") String startDate,
                                  @RequestParam("end_date") String endDate,
                                  @RequestParam(value = "weeks", defaultValue = "12") int weeks,
                                  @RequestParam(value = "excluded_weeks", required = false) String excludedWeeks,
                                  @RequestParam(value = "test_date_count", defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        // Validate semester format unless status is demo
        String semTrim = (semester != null ? semester.trim() : "");
        if (!"demo".equalsIgnoreCase(status) && !semTrim.isEmpty()) {
            if (!SEMESTER_PATTERN.matcher(semTrim).matches()) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "Semester must look like 2026-WS or 2026-SS.");
                redirectAttributes.addFlashAttribute("formTitle", title);
                redirectAttributes.addFlashAttribute("formSemester", semester);
                redirectAttributes.addFlashAttribute("formStudyProgram", studyProgram);
                redirectAttributes.addFlashAttribute("formCourseLevel", courseLevel);
                redirectAttributes.addFlashAttribute("formInstructor", instructor);
                redirectAttributes.addFlashAttribute("formStatus", status);
                redirectAttributes.addFlashAttribute("formStartDate", startDate);
                redirectAttributes.addFlashAttribute("formEndDate", endDate);
                redirectAttributes.addFlashAttribute("formWeeks", weeks);
                redirectAttributes.addFlashAttribute("formExcludedWeeks", excludedWeeks);
                redirectAttributes.addFlashAttribute("formTestDateCount", testDateCount);
                return "redirect:/courses/" + slug + "/instructor/courseruns/new";
            }
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(semTrim.isEmpty() ? null : semTrim);
        run.setStudyProgram(studyProgram != null && !studyProgram.isEmpty() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isEmpty() ? courseLevel : null);

        if (instructor != null && !instructor.isEmpty()) {
            userRepository.findById(Long.parseLong(instructor)).ifPresent(run::setInstructor);
        }

        // Normalise status to lowercase
        run.setStatus(status.toLowerCase(Locale.ROOT));
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks != null ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount);

        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course runs — edit form (spec 002)
    // =========================================================================

    @GetMapping("/courseruns/{id}/edit")
    public String showEditForm(@PathVariable String slug,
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

        // If validation failed and we have flash form data, override with it
        Object errorMessage = model.asMap().get("errorMessage");
        if (errorMessage != null) {
            String title = (String) model.asMap().get("formTitle");
            String sem = (String) model.asMap().get("formSemester");
            String sp = (String) model.asMap().get("formStudyProgram");
            String cl = (String) model.asMap().get("formCourseLevel");
            if (title != null) run.setTitle(title);
            if (sem != null) run.setSemester(sem.isEmpty() ? null : sem);
            if (sp != null) run.setStudyProgram(sp.isEmpty() ? null : sp);
            if (cl != null) run.setCourseLevel(cl.isEmpty() ? null : cl);
        }

        populateInstructorCandidates(model, course);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("currentUser", user);
        return "courses/courserun_form";
    }

    @PostMapping("/courseruns/{id}/edit")
    public String editCourseRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @RequestParam("title") String title,
                                @RequestParam(value = "semester", required = false) String semester,
                                @RequestParam(value = "study_program", required = false) String studyProgram,
                                @RequestParam(value = "course_level", required = false) String courseLevel,
                                @RequestParam(value = "instructor", required = false) String instructor,
                                @RequestParam(value = "status", defaultValue = "active") String status,
                                @RequestParam("start_date") String startDate,
                                @RequestParam("end_date") String endDate,
                                @RequestParam(value = "weeks", defaultValue = "12") int weeks,
                                @RequestParam(value = "excluded_weeks", required = false) String excludedWeeks,
                                @RequestParam(value = "test_date_count", defaultValue = "6") int testDateCount,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Validate semester format unless current status will be demo
        String semTrim = (semester != null ? semester.trim() : "");
        String normalizedStatus = status.toLowerCase(Locale.ROOT);
        if (!"demo".equals(normalizedStatus) && !semTrim.isEmpty()) {
            if (!SEMESTER_PATTERN.matcher(semTrim).matches()) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "Semester must look like 2026-WS or 2026-SS.");
                redirectAttributes.addFlashAttribute("formTitle", title);
                redirectAttributes.addFlashAttribute("formSemester", semester);
                redirectAttributes.addFlashAttribute("formStudyProgram", studyProgram);
                redirectAttributes.addFlashAttribute("formCourseLevel", courseLevel);
                redirectAttributes.addFlashAttribute("formInstructor", instructor);
                redirectAttributes.addFlashAttribute("formStatus", status);
                redirectAttributes.addFlashAttribute("formStartDate", startDate);
                redirectAttributes.addFlashAttribute("formEndDate", endDate);
                redirectAttributes.addFlashAttribute("formWeeks", weeks);
                redirectAttributes.addFlashAttribute("formExcludedWeeks", excludedWeeks);
                redirectAttributes.addFlashAttribute("formTestDateCount", testDateCount);
                return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit";
            }
        }

        run.setTitle(title);
        run.setSemester(semTrim.isEmpty() ? null : semTrim);
        run.setStudyProgram(studyProgram != null && !studyProgram.isEmpty() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isEmpty() ? courseLevel : null);

        if (instructor != null && !instructor.isEmpty()) {
            userRepository.findById(Long.parseLong(instructor)).ifPresent(run::setInstructor);
        } else {
            run.setInstructor(null);
        }

        run.setStatus(normalizedStatus);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks != null ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount);

        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    /** Populate model with assignable instructor candidates (staff users + course instructors). */
    private void populateInstructorCandidates(Model model, Course course) {
        List<User> assignableUsers = userRepository.findAssignableUsersForCourse(course.getId());
        model.addAttribute("assignableUsers", assignableUsers);
    }

    // =========================================================================
    // Course run schedule (existing, unchanged)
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
    // Test date creation (existing, now at run-scoped URL)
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
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        LocalDate date = LocalDate.parse(firstDate);
        LocalTime time = LocalTime.parse(firstTime);
        int count = (numberOfTests != null && numberOfTests > 0) ? numberOfTests : run.getTestDateCount();

        testDateRepository.deleteByCourseRun(run);

        List<TestDate> created = new ArrayList<>();
        int generated = 0;
        LocalDate current = date;
        while (generated < count) {
            TestDate td = new TestDate();
            td.setCourseRun(run);
            td.setScheduledAt(LocalDateTime.of(current, time));
            td.setRegistrationDeadline(LocalDateTime.of(current.minusDays(1), LocalTime.of(23, 59, 59)));
            testDateRepository.save(td);
            generated++;
            current = current.plusWeeks(intervalWeeks);
        }

        redirectAttributes.addFlashAttribute("successMessage", "Created " + generated + " test dates.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/schedule";
    }

    // =========================================================================
    // Test-dates pages (scoped to the run — relocated per spec 002 R5)
    // =========================================================================

    @GetMapping("/courseruns/{runId}/testdates")
    public String testDatesPage(@PathVariable String slug,
                                @PathVariable Long runId,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(runId)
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
        return "courses/test_dates";
    }

    // =========================================================================
    // Export test date registrations (existing)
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
        writer.println("Name,Email,Test,Registered At,Attended,Percentage,Passed,Notes");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");
        for (TestRegistration reg : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(reg).orElse(null);
            String attended = result != null ? (result.isAttended() ? "Yes" : "No") : "";
            String percentage = result != null && result.getPercentage() != null 
                ? String.valueOf(result.getPercentage()) : "";
            String passed = result != null && result.getPassed() != null
                ? (result.getPassed() ? "Yes" : "No") : "";
            String notes = result != null ? escapeCsvField(result.getNotes()) : "";
            writer.printf("%s,%s,%s,%s,%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    reg.getRegisteredAt().format(fmt),
                    attended,
                    percentage,
                    passed,
                    notes);
        }
    }

    // =========================================================================
    // Record test results (existing)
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
                                    Model model,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);
        
        Map<Long, String> errorsByRegistration = new HashMap<>();
        boolean hasErrors = false;
        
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
                    double value = Double.parseDouble(percentageStr.trim());
                    if (value < 0 || value > 100) {
                        errorsByRegistration.put(reg.getId(), 
                                "Score must be between 0 and 100. Entered: " + percentageStr);
                        hasErrors = true;
                        continue;
                    }
                    result.setPercentage(value);
                } catch (NumberFormatException e) {
                    errorsByRegistration.put(reg.getId(), 
                            "Invalid score format. Entered: " + percentageStr);
                    hasErrors = true;
                    continue;
                }
            } else {
                result.setPercentage(null);
            }

            String passedStr = params.get(prefix + "passed");
            if (passedStr != null && !passedStr.isBlank()) {
                result.setPassed("true".equals(passedStr) || "on".equals(passedStr));
            }

            String notes = params.get(prefix + "notes");
            result.setNotes(notes);

            testResultRepository.save(result);
        }

        if (hasErrors) {
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("testDate", testDate);
            model.addAttribute("registrations", registrations);
            model.addAttribute("errorsByRegistrationId", errorsByRegistration);
            
            Map<Long, TestResult> resultByRegistrationId = new HashMap<>();
            for (TestRegistration reg : registrations) {
                testResultRepository.findByTestRegistration(reg).ifPresent(r -> resultByRegistrationId.put(reg.getId(), r));
            }
            model.addAttribute("results", resultByRegistrationId);
            model.addAttribute("currentUser", user);
            return "courses/record_test_results";
        }

        redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
