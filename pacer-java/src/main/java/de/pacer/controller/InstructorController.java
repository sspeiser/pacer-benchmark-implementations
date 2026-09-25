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
import java.util.stream.Stream;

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

    /**
     * Get the set of candidate instructors: all staff users + all course instructors.
     */
    private List<User> getCandidateInstructors(Course course) {
        // Staff users
        List<User> staffUsers = userRepository.findAll().stream()
                .filter(User::isStaff)
                .toList();

        // Course instructors
        List<User> courseInstructors = courseUserRepository.findInstructorUserIdsByCourse(course).stream()
                .map(id -> {
                    Optional<User> u = userRepository.findById(id);
                    return u.orElse(null);
                })
                .filter(Objects::nonNull)
                .toList();

        // Merge, deduplicate by id
        Map<Long, User> seen = new LinkedHashMap<>();
        for (User u : staffUsers) {
            seen.put(u.getId(), u);
        }
        for (User u : courseInstructors) {
            seen.merge(u.getId(), u, (existing, replacement) -> existing);
        }

        return new ArrayList<>(seen.values());
    }

    /**
     * Validate semester format. Only enforced when status is NOT Demo.
     */
    private boolean isValidSemesterFormat(String semester) {
        return semester == null || semester.isBlank() 
                || semester.matches("^\\d{4}-(SS|WS)$");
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
    // Course runs list
    // =========================================================================

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @AuthenticationPrincipal UserDetails principal,
                                 @RequestParam(required = false, defaultValue = "all") String status,
                                 @RequestParam(required = false, defaultValue = "all") String scope,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Resolve runs based on filters
        List<CourseRun> runs;
        CourseRun.Status statusFilter = null;
        if (!"all".equalsIgnoreCase(status)) {
            try {
                statusFilter = CourseRun.Status.valueOf(status.toUpperCase());
            } catch (IllegalArgumentException e) {
                statusFilter = null; // Invalid, show all
            }
        }

        Long instructorId = null;
        if ("my".equalsIgnoreCase(scope)) {
            instructorId = user.getId();
        }

        if (statusFilter != null && instructorId != null) {
            runs = courseRunRepository.findByCourseAndStatusAndInstructorSorted(course.getId(), statusFilter, instructorId);
        } else if (statusFilter != null) {
            runs = courseRunRepository.findByCourseAndStatusSorted(course.getId(), statusFilter);
        } else if (instructorId != null) {
            runs = courseRunRepository.findByCourseAndInstructorSorted(course.getId(), instructorId);
        } else {
            runs = courseRunRepository.findByCourseSorted(course.getId());
        }

        // Build test date counts per run
        Map<Long, Long> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            testDateCounts.put(run.getId(), (long) testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
        }

        // Build enrollment counts per run
        Map<Long, Long> enrollmentCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("statusFilter", status);
        model.addAttribute("scope", scope);
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course run create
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
        run.setStatus(CourseRun.Status.ACTIVE);
        run.setWeeks(12);
        run.setExcludedWeeks("[]");
        run.setTestDateCount(6);
        run.setEnrollmentOpen(true);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructors", getCandidateInstructors(course));
        model.addAttribute("studyPrograms", List.of("BIF", "BWI"));
        model.addAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
        model.addAttribute("currentUser", user);
        return "courses/courseruns/new";
    }

    @PostMapping("/courseruns")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(name = "study_program", required = false) String studyProgram,
                                  @RequestParam(name = "course_level", required = false) String courseLevel,
                                  @RequestParam(required = false) String instructor,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam String startDate,
                                  @RequestParam String endDate,
                                  @RequestParam(name = "weeks", defaultValue = "12") int weeks,
                                  @RequestParam(required = false) String excludedWeeks,
                                  @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes,
                                  Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Validate status value
        CourseRun.Status newStatus;
        try {
            newStatus = CourseRun.Status.valueOf(status.toUpperCase());
        } catch (IllegalArgumentException e) {
            model.addAttribute("errorMessage", "Invalid status.");
            return showCreateForm(slug, principal, model);
        }

        // Validate semester format (only if not Demo)
        if (!CourseRun.Status.DEMO.equals(newStatus)) {
            if (semester != null && !semester.isBlank() && !isValidSemesterFormat(semester)) {
                model.addAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
                model.addAttribute("semesterError", true);
                // Rebuild form with submitted values
                model.addAttribute("submittedTitle", title);
                model.addAttribute("submittedSemester", semester);
                model.addAttribute("submittedStudyProgram", studyProgram);
                model.addAttribute("submittedCourseLevel", courseLevel);
                model.addAttribute("submittedInstructor", instructor);
                model.addAttribute("submittedStatus", status);
                model.addAttribute("submittedStartDate", startDate);
                model.addAttribute("submittedEndDate", endDate);
                model.addAttribute("ctx", ctx);
                model.addAttribute("course", course);
                model.addAttribute("instructors", getCandidateInstructors(course));
                model.addAttribute("studyPrograms", List.of("BIF", "BWI"));
                model.addAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
                model.addAttribute("currentUser", user);
                return "courses/courseruns/new";
            }
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(semester != null && !semester.isBlank() ? semester : null);
        run.setStudyProgram(studyProgram != null && !studyProgram.isBlank() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isBlank() ? courseLevel : null);

        if (instructor != null && !instructor.isBlank()) {
            try {
                User assignedInstructor = userRepository.findById(Long.parseLong(instructor))
                        .orElse(null);
                run.setInstructor(assignedInstructor);
            } catch (NumberFormatException e) {
                // ignore, instructor stays null
            }
        }

        run.setStatus(newStatus);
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
    // Course run edit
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

        CourseRun run = courseRunRepository.findWithInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructors", getCandidateInstructors(course));
        model.addAttribute("studyPrograms", List.of("BIF", "BWI"));
        model.addAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
        model.addAttribute("currentUser", user);
        return "courses/courseruns/edit";
    }

    @PostMapping("/courseruns/{id}")
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(name = "study_program", required = false) String studyProgram,
                                  @RequestParam(name = "course_level", required = false) String courseLevel,
                                  @RequestParam(required = false) String instructor,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam String startDate,
                                  @RequestParam String endDate,
                                  @RequestParam(name = "weeks", defaultValue = "12") int weeks,
                                  @RequestParam(required = false) String excludedWeeks,
                                  @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes,
                                  Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Validate status value
        CourseRun.Status newStatus;
        try {
            newStatus = CourseRun.Status.valueOf(status.toUpperCase());
        } catch (IllegalArgumentException e) {
            model.addAttribute("errorMessage", "Invalid status.");
            return showEditForm(slug, id, principal, model);
        }

        // Validate semester format (only if not Demo)
        if (!CourseRun.Status.DEMO.equals(newStatus)) {
            if (semester != null && !semester.isBlank() && !isValidSemesterFormat(semester)) {
                model.addAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
                model.addAttribute("semesterError", true);
                CourseRun runForEdit = courseRunRepository.findWithInstructorById(id)
                        .filter(r -> r.getCourse().getId().equals(course.getId()))
                        .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
                model.addAttribute("run", runForEdit);
                model.addAttribute("submittedTitle", title);
                model.addAttribute("submittedSemester", semester);
                model.addAttribute("submittedStudyProgram", studyProgram);
                model.addAttribute("submittedCourseLevel", courseLevel);
                model.addAttribute("submittedInstructor", instructor);
                model.addAttribute("submittedStatus", status);
                model.addAttribute("submittedStartDate", startDate);
                model.addAttribute("submittedEndDate", endDate);
                model.addAttribute("ctx", ctx);
                model.addAttribute("course", course);
                model.addAttribute("instructors", getCandidateInstructors(course));
                model.addAttribute("studyPrograms", List.of("BIF", "BWI"));
                model.addAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
                model.addAttribute("currentUser", user);
                return "courses/courseruns/edit";
            }
        }

        run.setTitle(title);
        run.setSemester(semester != null && !semester.isBlank() ? semester : null);
        run.setStudyProgram(studyProgram != null && !studyProgram.isBlank() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isBlank() ? courseLevel : null);

        if (instructor != null && !instructor.isBlank()) {
            try {
                User assignedInstructor = userRepository.findById(Long.parseLong(instructor))
                        .orElse(null);
                run.setInstructor(assignedInstructor);
            } catch (NumberFormatException e) {
                run.setInstructor(null);
            }
        } else {
            run.setInstructor(null);
        }

        run.setStatus(newStatus);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks != null ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount);

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course run schedule (test dates page)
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
    // Test dates page (relocated to run scope)
    // =========================================================================

    @GetMapping("/courseruns/{id}/testdates")
    public String testDates(@PathVariable String slug,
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
        return "courses/testdates";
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
    // Export test date registrations (relocated to run scope)
    // =========================================================================

    @GetMapping("/courseruns/{runId}/testdates/{id}/export")
    public void exportTestDate(@PathVariable String slug,
                               @PathVariable Long runId,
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
        writer.println("Name,Email,Test,Registered At");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");
        for (TestRegistration reg : registrations) {
            writer.printf("%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    reg.getRegisteredAt().format(fmt));
        }
    }

    // =========================================================================
    // Record test results (relocated to run scope)
    // =========================================================================

    @GetMapping("/courseruns/{runId}/testdates/{id}/results")
    public String testResultsForm(@PathVariable String slug,
                                  @PathVariable Long runId,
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

    @PostMapping("/courseruns/{runId}/testdates/{id}/results")
    public String recordTestResults(@PathVariable String slug,
                                    @PathVariable Long runId,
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

        // Validate all scores first – reject submission if any value is outside 0-100.
        java.util.List<String> errors = new ArrayList<>();
        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String scoreStr = params.get(prefix + "scorePercentage");
            if (scoreStr != null && !scoreStr.isBlank()) {
                try {
                    double val = Double.parseDouble(scoreStr.trim());
                    if (val < 0 || val > 100) {
                        errors.add("Score for " + reg.getUser().getDisplayName()
                                + " must be between 0 and 100 (got " + val + ").");
                    }
                } catch (NumberFormatException ex) {
                    errors.add("Invalid score value for " + reg.getUser().getDisplayName() + ": " + scoreStr.trim());
                }
            }
        }

        if (!errors.isEmpty()) {
            // Rebuild model and re-show form with error.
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
            model.addAttribute("scoreErrors", errors);
            return "courses/record_test_results";
        }

        // All valid – save results.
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

            String scoreStr = params.get(prefix + "scorePercentage");
            if (scoreStr != null && !scoreStr.isBlank()) {
                try {
                    result.setScorePercentage(Double.parseDouble(scoreStr.trim()));
                } catch (NumberFormatException ignored) {}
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
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/testdates/" + id + "/results";
    }

    // =========================================================================
    // Backward-compatible routes for old test-date URLs
    // These redirect to the new run-scoped test-dates URLs
    // =========================================================================

    @GetMapping("/test-dates/{id}/export")
    public String exportTestDateLegacy(@PathVariable String slug,
                                       @PathVariable Long id,
                                       RedirectAttributes redirectAttributes) {
        TestDate td = testDateRepository.findWithCourseRunById(id).orElse(null);
        if (td == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Test date not found");
        }
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + td.getCourseRun().getId() 
                + "/testdates/" + id + "/export";
    }

    @GetMapping("/test-dates/{id}/results")
    public String testResultsFormLegacy(@PathVariable String slug,
                                        @PathVariable Long id,
                                        RedirectAttributes redirectAttributes) {
        TestDate td = testDateRepository.findWithCourseRunById(id).orElse(null);
        if (td == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Test date not found");
        }
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + td.getCourseRun().getId() 
                + "/testdates/" + id + "/results";
    }

    @PostMapping("/test-dates/{id}/results")
    public String recordTestResultsLegacy(@PathVariable String slug,
                                          @PathVariable Long id,
                                          RedirectAttributes redirectAttributes) {
        // Legacy POST - just forward to new route which will handle it
        TestDate td = testDateRepository.findWithCourseRunById(id).orElse(null);
        if (td == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Test date not found");
        }
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + td.getCourseRun().getId() 
                + "/testdates/" + id + "/results";
    }
}
