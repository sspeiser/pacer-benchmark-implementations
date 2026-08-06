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
import java.math.BigDecimal;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.time.format.DateTimeFormatter;
import java.util.*;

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
    private final TestRepository testRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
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
                                TestRepository testRepository,
                                TestRegistrationRepository testRegistrationRepository,
                                TestResultRepository testResultRepository,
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
        this.testRepository = testRepository;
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

    private boolean canManageEnrollments(CourseContext ctx) {
        return ctx.canInstruct();
    }

    private String enrollmentChangeDenied(String slug, Long runId, RedirectAttributes ra) {
        ra.addFlashAttribute("errorMessage", "Only instructors can change enrollments.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/enrollments/";
    }

    // Available to the shared instructor navigation on every instructor page.
    @ModelAttribute("instructorRuns")
    public List<CourseRun> instructorRuns(@PathVariable(name = "slug", required = false) String slug,
                                          @AuthenticationPrincipal UserDetails principal) {
        if (slug == null || principal == null) return List.of();
        User user = resolveUser(principal);
        return courseRepository.findBySlug(slug)
                .map(course -> courseRunRepository.findByCourseAndStatusAndInstructorOrderByStartDate(course, "active", user))
                .orElse(List.of());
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

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(defaultValue = "all") String status,
                                 @RequestParam(defaultValue = "all") String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);

        List<CourseRun> runs = courseRunRepository.findForManagementByCourse(course);
        if (!"all".equals(status)) {
            runs = runs.stream().filter(run -> status.equals(run.getStatus())).toList();
        }
        if ("my".equals(scope)) {
            runs = runs.stream().filter(run -> run.getInstructor() != null && run.getInstructor().getId().equals(user.getId())).toList();
        }
        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, List<TestDate>> testDatesByCourseRunId = new HashMap<>();
        Map<Long, Integer> registrationCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countProgressionByCourseRun(run));
            List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
            testDatesByCourseRunId.put(run.getId(), testDates);
            for (TestDate td : testDates) {
                registrationCounts.put(td.getId(), testRegistrationRepository.findByTestDateWithDetails(td).size());
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDatesByCourseRunId", testDatesByCourseRunId);
        model.addAttribute("registrationCounts", registrationCounts);
        model.addAttribute("currentUser", user);
        model.addAttribute("selectedStatus", status);
        model.addAttribute("selectedScope", scope);
        model.addAttribute("canManageEnrollments", canManageEnrollments(ctx));
        return "courses/manage_course_runs";
    }

    @GetMapping("/courseruns/new")
    public String newCourseRun(@PathVariable String slug, @AuthenticationPrincipal UserDetails principal, Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseRun run = new CourseRun();
        run.setStatus("active");
        model.addAttribute("ctx", ctx); model.addAttribute("course", course); model.addAttribute("run", run);
        model.addAttribute("canManageEnrollments", canManageEnrollments(ctx));
        model.addAttribute("instructors", instructorCandidates(course, null));
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/new")
    public String createCourseRun(@PathVariable String slug, @RequestParam Map<String, String> form,
                                  @AuthenticationPrincipal UserDetails principal, RedirectAttributes ra, Model model) {
        return saveCourseRun(slug, null, form, principal, ra, model);
    }

    @GetMapping("/courseruns/{id}/edit")
    public String editCourseRun(@PathVariable String slug, @PathVariable Long id, @AuthenticationPrincipal UserDetails principal, Model model) {
        User user = resolveUser(principal); Course course = resolveCourse(slug); CourseContext ctx = buildContext(user, course);
        CourseRun run = runForCourse(id, course);
        model.addAttribute("ctx", ctx); model.addAttribute("course", course); model.addAttribute("run", run);
        model.addAttribute("canManageEnrollments", canManageEnrollments(ctx));
        model.addAttribute("instructors", instructorCandidates(course, run.getInstructor()));
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/{id}/edit")
    public String updateCourseRun(@PathVariable String slug, @PathVariable Long id, @RequestParam Map<String, String> form,
                                  @AuthenticationPrincipal UserDetails principal, RedirectAttributes ra, Model model) {
        return saveCourseRun(slug, id, form, principal, ra, model);
    }

    private String saveCourseRun(String slug, Long id, Map<String, String> form, UserDetails principal, RedirectAttributes ra, Model model) {
        User user = resolveUser(principal); Course course = resolveCourse(slug); CourseContext ctx = buildContext(user, course);
        if (!canManageEnrollments(ctx)) {
            ra.addFlashAttribute("errorMessage", "Only instructors can change enrollments.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/";
        }
        String status = form.getOrDefault("status", "active");
        String semester = blankToNull(form.get("semester"));
        if (!"demo".equals(status) && semester != null && !semester.matches("^\\d{4}-(SS|WS)$")) {
            model.addAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
            CourseRun failed = id == null ? new CourseRun() : runForCourse(id, course);
            populateRun(failed, form, course);
            model.addAttribute("ctx", ctx); model.addAttribute("course", course); model.addAttribute("run", failed);
            model.addAttribute("canManageEnrollments", canManageEnrollments(ctx));
            model.addAttribute("instructors", instructorCandidates(course, failed.getInstructor()));
            return "courses/course_run_form";
        }
        CourseRun run = id == null ? new CourseRun() : runForCourse(id, course);
        populateRun(run, form, course);
        courseRunRepository.save(run);
        ra.addFlashAttribute("successMessage", id == null ? "Course run created." : "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    private void populateRun(CourseRun run, Map<String, String> form, Course course) {
        run.setCourse(course); run.setTitle(form.get("title")); run.setSemester(blankToNull(form.get("semester")));
        run.setStudyProgram(blankToNull(form.get("study_program"))); run.setCourseLevel(blankToNull(form.get("course_level")));
        run.setStatus(form.getOrDefault("status", "active"));
        String instructorId = blankToNull(form.get("instructor"));
        run.setInstructor(instructorId == null ? null : userRepository.findById(Long.valueOf(instructorId)).orElse(null));
        run.setStartDate(LocalDate.parse(form.get("start_date"))); run.setEndDate(LocalDate.parse(form.get("end_date")));
        if (form.containsKey("weeks")) run.setWeeks(Integer.parseInt(form.get("weeks")));
        if (form.containsKey("excluded_weeks")) run.setExcludedWeeks(form.get("excluded_weeks"));
        if (form.containsKey("test_date_count")) run.setTestDateCount(Integer.parseInt(form.get("test_date_count")));
    }

    private List<User> instructorCandidates(Course course, User current) {
        Map<Long, User> users = new TreeMap<>();
        for (User staff : userRepository.findByIsStaffTrueOrderByUsername()) users.put(staff.getId(), staff);
        for (CourseUser instructor : courseUserRepository.findInstructorsByCourse(course)) users.put(instructor.getUser().getId(), instructor.getUser());
        if (current != null) users.put(current.getId(), current);
        return users.values().stream().sorted(Comparator.comparing(User::getUsername)).toList();
    }

    private CourseRun runForCourse(Long id, Course course) {
        return courseRunRepository.findWithCourseById(id).filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
    }
    private String blankToNull(String value) { return value == null || value.isBlank() ? null : value; }

    @GetMapping({"/courseruns/{id}/schedule", "/courseruns/{id}/schedule/"})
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
    // Run overview and enrollments
    // =========================================================================

    @GetMapping("/courseruns/{id}/overview/")
    public String courseRunOverview(@PathVariable String slug, @PathVariable Long id,
                                    @RequestParam(required = false) String format,
                                    @AuthenticationPrincipal UserDetails principal, Model model,
                                    HttpServletResponse response) throws Exception {
        User user = resolveUser(principal); Course course = resolveCourse(slug); CourseContext ctx = buildContext(user, course); requireInstructor(ctx);
        CourseRun run = runForCourse(id, course);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findProgressionByCourseRun(run);
        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment enrollment : enrollments) enrolledUserIds.add(enrollment.getUser().getId());
        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course).stream()
                .filter(participant -> enrolledUserIds.contains(participant.getUser().getId())).toList();
        ProgressService.CourseRunOverview overview = progressService.getCourseRunOverview(course, participants);
        List<ProgressService.CourseRunOverviewRow> rows = overview.rows();
        if ("csv".equals(format)) {
            response.setContentType("text/csv"); response.setHeader("Content-Disposition", "attachment; filename=\"overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Units Completed,Tests Passed,Test Failures,Open Failures,Days Since Last Attended,Registered Ahead,Status");
            for (var row : rows) writer.printf("%s,%s,%d,%d,%d,%s,%s,%s,%s%n", row.user().getDisplayName(), row.user().getEmail(), row.unitsCompleted(), row.testsPassed(), row.testFailures(), row.openFailures() == null ? "—" : row.openFailures(), row.daysSinceLastAttended() == null ? "—" : row.daysSinceLastAttended(), row.registeredAhead() ? "✓" : "", row.status().label());
            return null;
        }
        model.addAttribute("ctx", ctx); model.addAttribute("course", course); model.addAttribute("run", run); model.addAttribute("rows", rows); model.addAttribute("testSummary", overview.testSummary()); model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
    }

    /** A read-only, course-wide view of a participant reached from a run overview. */
    @GetMapping("/courseruns/{id}/participants/{participantId}")
    public String participantDetail(@PathVariable String slug, @PathVariable Long id,
                                    @PathVariable Long participantId,
                                    @AuthenticationPrincipal UserDetails principal, Model model) {
        User instructor = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(instructor, course);
        requireInstructor(ctx);
        CourseRun run = runForCourse(id, course);

        User student = userRepository.findById(participantId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        CourseUser participant = courseUserRepository.findByUserAndCourse(student, course)
                .filter(CourseUser::isParticipant)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        // The lookup above leaves CourseUser.user lazy; use the resolved user for
        // the progress service after its repository transaction has closed.
        participant.setUser(student);
        // A detail is only exposed for someone visible in the run from which it was linked.
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(participant.getUser(), run).isEmpty()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }

        ProgressService.CourseRunOverview overview = progressService.getCourseRunOverview(course, List.of(participant));
        ProgressService.CourseRunOverviewRow statistics = overview.rows().stream().findFirst()
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Test nextTest = statistics.nextTestId() == null ? null : tests.stream()
                .filter(test -> test.getId().equals(statistics.nextTestId())).findFirst().orElse(null);

        List<CourseRunEnrollment> courseRuns = new ArrayList<>(
                courseRunEnrollmentRepository.findByUserAndCourseId(participant.getUser(), course.getId()));
        courseRuns.sort(Comparator.comparingInt(CourseRunEnrollment::getSequence));
        List<UnitProgress> unitProgress = unitProgressRepository
                .findByUserAndCourseIdFetchUnit(participant.getUser(), course.getId()).stream()
                .filter(progress -> progress.getStartedAt() != null)
                .sorted(Comparator.comparingInt(progress -> progress.getUnit().getRunningNumber()))
                .toList();
        List<TestRegistration> registrations = testRegistrationRepository
                .findWithDetailsByUserAndCourseId(participant.getUser(), course.getId());
        Map<Long, TestResult> results = new HashMap<>();
        for (TestRegistration registration : registrations) {
            testResultRepository.findByTestRegistration(registration)
                    .ifPresent(result -> results.put(registration.getId(), result));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("participant", participant);
        model.addAttribute("statistics", statistics);
        model.addAttribute("nextTest", nextTest);
        model.addAttribute("courseRuns", courseRuns);
        model.addAttribute("unitProgress", unitProgress);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", results);
        model.addAttribute("currentUser", instructor);
        return "courses/participant_detail";
    }

    @GetMapping("/courseruns/{id}/enrollments/")
    public String enrollments(@PathVariable String slug, @PathVariable Long id, @AuthenticationPrincipal UserDetails principal, Model model) {
        User user = resolveUser(principal); Course course = resolveCourse(slug); CourseContext ctx = buildContext(user, course);
        CourseRun run = runForCourse(id, course);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRun(run);
        Set<Long> ids = new HashSet<>(); for (CourseRunEnrollment enrollment : enrollments) ids.add(enrollment.getUser().getId());
        List<CourseRun> allRuns = courseRunRepository.findByCourseOrderByStartDate(course);
        Map<Long, List<CourseRun>> moveCandidates = new HashMap<>();
        for (CourseRunEnrollment enrollment : enrollments) {
            Set<Long> heldRunIds = new HashSet<>();
            for (CourseRunEnrollment held : courseRunEnrollmentRepository.findByUserAndCourseId(enrollment.getUser(), course.getId())) {
                heldRunIds.add(held.getCourseRun().getId());
            }
            moveCandidates.put(enrollment.getId(), allRuns.stream()
                    .filter(candidate -> !heldRunIds.contains(candidate.getId())).toList());
        }
        model.addAttribute("ctx", ctx); model.addAttribute("course", course); model.addAttribute("run", run); model.addAttribute("enrollments", enrollments);
        model.addAttribute("moveCandidates", moveCandidates);
        model.addAttribute("availableParticipants", courseUserRepository.findParticipantsByCourse(course).stream().filter(cu -> !ids.contains(cu.getUser().getId())).toList());
        model.addAttribute("canManageEnrollments", canManageEnrollments(ctx));
        return "courses/course_run_enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments/")
    public String enrollInRun(@PathVariable String slug, @PathVariable Long id, @RequestParam("course_user_id") Long courseUserId,
                              @AuthenticationPrincipal UserDetails principal, RedirectAttributes ra) {
        User user = resolveUser(principal); Course course = resolveCourse(slug); CourseContext ctx = buildContext(user, course);
        if (!canManageEnrollments(ctx)) return enrollmentChangeDenied(slug, id, ra);
        CourseRun run = runForCourse(id, course);
        CourseUser participant = courseUserRepository.findWithUserAndCourseById(courseUserId).filter(cu -> cu.getCourse().getId().equals(course.getId()) && cu.isParticipant()).orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(participant.getUser(), run).isEmpty()) {
            CourseRunEnrollment enrollment = new CourseRunEnrollment(); enrollment.setUser(participant.getUser()); enrollment.setCourseRun(run); courseRunEnrollmentRepository.save(enrollment);
        }
        ra.addFlashAttribute("successMessage", "Enrolled " + participant.getUser().getUsername() + " in " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    @PostMapping("/courseruns/{id}/enrollments/{enrollmentId}/remove")
    public String removeFromRun(@PathVariable String slug, @PathVariable Long id, @PathVariable Long enrollmentId,
                                @AuthenticationPrincipal UserDetails principal, RedirectAttributes ra) {
        User user = resolveUser(principal); Course course = resolveCourse(slug); CourseContext ctx = buildContext(user, course);
        if (!canManageEnrollments(ctx)) return enrollmentChangeDenied(slug, id, ra);
        CourseRun run = runForCourse(id, course);
        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findWithDetailsById(enrollmentId).filter(e -> e.getCourseRun().getId().equals(run.getId())).orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        String username = enrollment.getUser().getUsername(); courseRunEnrollmentRepository.delete(enrollment);
        ra.addFlashAttribute("successMessage", "Removed " + username + " from " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    @PostMapping("/courseruns/{id}/enrollments/{enrollmentId}/move")
    @Transactional
    public String moveToRun(@PathVariable String slug, @PathVariable Long id, @PathVariable Long enrollmentId,
                            @RequestParam("target_run_id") Long targetRunId,
                            @AuthenticationPrincipal UserDetails principal, RedirectAttributes ra) {
        User user = resolveUser(principal); Course course = resolveCourse(slug); CourseContext ctx = buildContext(user, course);
        if (!canManageEnrollments(ctx)) return enrollmentChangeDenied(slug, id, ra);
        CourseRun source = runForCourse(id, course);
        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findWithDetailsById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(source.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        CourseRun target = runForCourse(targetRunId, course);
        if (target.getId().equals(source.getId()) || courseRunEnrollmentRepository.findByUserAndCourseRun(enrollment.getUser(), target).isPresent()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Invalid target course run");
        }
        String username = enrollment.getUser().getUsername();
        CourseRunEnrollment replacement = new CourseRunEnrollment();
        replacement.setUser(enrollment.getUser()); replacement.setCourseRun(target); replacement.setSequence(enrollment.getSequence());
        courseRunEnrollmentRepository.save(replacement);
        courseRunEnrollmentRepository.delete(enrollment);
        ra.addFlashAttribute("successMessage", "Moved " + username + " to " + target.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    // =========================================================================
    // Test dates
    // =========================================================================

    @GetMapping("/courseruns/{id}/testdates/")
    public String testDates(@PathVariable String slug, @PathVariable Long id,
                            @AuthenticationPrincipal UserDetails principal, Model model) {
        User user = resolveUser(principal); Course course = resolveCourse(slug); CourseContext ctx = buildContext(user, course); requireInstructor(ctx);
        CourseRun run = runForCourse(id, course);
        model.addAttribute("ctx", ctx); model.addAttribute("course", course); model.addAttribute("run", run);
        model.addAttribute("testDates", testDateRepository.findByCourseRunOrderByScheduledAt(run));
        model.addAttribute("currentUser", user);
        return "courses/course_run_test_dates";
    }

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

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Map<Long, Long> nextTestIds = new HashMap<>();
        for (CourseUser participant : participants) {
            nextNotYetPassedTest(participant.getUser(), course, tests)
                    .ifPresent(test -> nextTestIds.put(participant.getUser().getId(), test.getId()));
        }

        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("participants", participants);
        model.addAttribute("tests", tests);
        model.addAttribute("nextTestIds", nextTestIds);
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    @PostMapping("/test-dates/{id}/results/add-participant")
    public String addTestParticipant(@PathVariable String slug, @PathVariable Long id,
                                     @RequestParam("participant_id") Long participantId,
                                     @RequestParam(value = "test_id", required = false) Long requestedTestId,
                                     @AuthenticationPrincipal UserDetails principal,
                                     RedirectAttributes ra) {
        User instructor = resolveUser(principal);
        Course course = resolveCourse(slug);
        requireInstructor(buildContext(instructor, course));
        TestDate testDate = testDateForCourse(id, course);
        CourseUser participant = courseUserRepository.findWithUserAndCourseById(participantId)
                .filter(cu -> cu.getCourse().getId().equals(course.getId()) && cu.isParticipant())
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        Test test = requestedOrNextTest(requestedTestId, participant.getUser(), course);
        if (testRegistrationRepository.findByUserAndTestAndTestDate(participant.getUser(), test, testDate).isPresent()) {
            ra.addFlashAttribute("errorMessage", participant.getUser().getUsername() + " is already registered for " + test.getTitle() + " on this date.");
        } else {
            TestRegistration registration = new TestRegistration();
            registration.setUser(participant.getUser());
            registration.setTest(test);
            registration.setTestDate(testDate);
            testRegistrationRepository.save(registration);
            ra.addFlashAttribute("successMessage", participant.getUser().getUsername() + " was registered for " + test.getTitle() + ".");
        }
        return resultsRedirect(slug, id);
    }

    @PostMapping("/test-dates/{id}/results/{registrationId}/change-test")
    public String changeRegistrationTest(@PathVariable String slug, @PathVariable Long id,
                                         @PathVariable Long registrationId,
                                         @RequestParam(value = "test_id", required = false) Long requestedTestId,
                                         @AuthenticationPrincipal UserDetails principal,
                                         RedirectAttributes ra) {
        User instructor = resolveUser(principal);
        Course course = resolveCourse(slug);
        requireInstructor(buildContext(instructor, course));
        TestDate testDate = testDateForCourse(id, course);
        TestRegistration registration = testRegistrationRepository.findWithTestDateById(registrationId)
                .filter(reg -> reg.getTestDate().getId().equals(testDate.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        Test test = requestedOrNextTest(requestedTestId, registration.getUser(), course);
        Optional<TestRegistration> existing = testRegistrationRepository.findByUserAndTestAndTestDate(registration.getUser(), test, testDate);
        if (existing.isPresent() && !existing.get().getId().equals(registration.getId())) {
            ra.addFlashAttribute("errorMessage", registration.getUser().getUsername() + " is already registered for " + test.getTitle() + " on this date.");
        } else {
            registration.setTest(test);
            testRegistrationRepository.save(registration);
            ra.addFlashAttribute("successMessage", registration.getUser().getUsername() + " was moved to " + test.getTitle() + ".");
        }
        return resultsRedirect(slug, id);
    }

    private TestDate testDateForCourse(Long id, Course course) {
        return testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
    }

    private String resultsRedirect(String slug, Long id) {
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    private Test requestedOrNextTest(Long requestedTestId, User participant, Course course) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        if (requestedTestId != null) {
            return tests.stream().filter(test -> test.getId().equals(requestedTestId)).findFirst()
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.BAD_REQUEST, "Test does not belong to this course"));
        }
        return nextNotYetPassedTest(participant, course, tests)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.BAD_REQUEST, "Choose a test for this participant"));
    }

    private Optional<Test> nextNotYetPassedTest(User participant, Course course, List<Test> tests) {
        Set<Long> passedTestIds = new HashSet<>(testResultRepository.findPassedTestIdsByUserAndCourse(participant, course));
        return tests.stream().filter(test -> !passedTestIds.contains(test.getId())).findFirst();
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

        // Validate every submitted score before changing any result.  In particular, an
        // invalid score must not overwrite an already-recorded percentage.
        Map<Long, BigDecimal> percentages = new HashMap<>();
        for (TestRegistration reg : registrations) {
            String value = params.get("reg_" + reg.getId() + "_percentage");
            if (value == null || value.isBlank()) continue;
            try {
                BigDecimal percentage = new BigDecimal(value.trim());
                if (percentage.compareTo(BigDecimal.ZERO) < 0
                        || percentage.compareTo(new BigDecimal("100")) > 0) {
                    redirectAttributes.addFlashAttribute("errorMessage", "Score must be a percentage between 0 and 100.");
                    return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
                }
                percentages.put(reg.getId(), percentage);
            } catch (NumberFormatException ex) {
                redirectAttributes.addFlashAttribute("errorMessage", "Score must be a percentage between 0 and 100.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
        }

        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            String passedStr = params.get(prefix + "passed");
            String notes = params.get(prefix + "notes");
            Optional<TestResult> existing = testResultRepository.findByTestRegistration(reg);
            // Do not create an outcome merely because an untouched, blank row was submitted.
            if (existing.isEmpty() && attendedStr == null && !percentages.containsKey(reg.getId())
                    && (passedStr == null || passedStr.isBlank()) && (notes == null || notes.isBlank())) continue;

            TestResult result = existing.orElse(new TestResult());
            result.setTestRegistration(reg);
            result.setAttended("on".equals(attendedStr) || "true".equals(attendedStr));
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);
            if (percentages.containsKey(reg.getId())) result.setPercentage(percentages.get(reg.getId()));
            if (passedStr != null && !passedStr.isBlank()) {
                result.setPassed("true".equals(passedStr) || "on".equals(passedStr));
            }
            result.setNotes(notes);
            testResultRepository.save(result);
        }

        redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
