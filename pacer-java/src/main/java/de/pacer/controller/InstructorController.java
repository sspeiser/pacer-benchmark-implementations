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
import org.springframework.validation.BindingResult;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.mvc.support.RedirectAttributes;

import java.io.PrintWriter;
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
    // Course runs list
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

        List<CourseRun> allRuns = courseRunRepository.findByCourseOrderByStartDate(course);

        // Apply scope filter: "My runs" = instructor_id == current user; default or "All runs" = none
        if ("my-runs".equals(scope)) {
            allRuns = allRuns.stream()
                .filter(r -> r.getInstructor() != null && r.getInstructor().getId() != null && r.getInstructor().getId().equals(user.getId()))
                .toList();
        }

        // Apply status filter
        if (status != null && !"All".equals(status)) {
            String lowerStatus = status.toLowerCase(Locale.ROOT);
            allRuns = allRuns.stream()
                .filter(r -> r.getStatus() != null && r.getStatus().toLowerCase(Locale.ROOT).equals(lowerStatus))
                .toList();
        }

        // Sort by semester descending, then study program ascending, then course level ascending
        // Runs with unset identity attributes sort last
        allRuns.sort((a, b) -> {
            String semA = a.getSemester();
            String semB = b.getSemester();
            if (semA == null && semB == null) {}
            else if (semA == null) return 1;
            else if (semB == null) return -1;
            else { int c = semB.compareTo(semA); if (c != 0) return c; }

            String progA = a.getStudyProgram() != null ? a.getStudyProgram() : "";
            String progB = b.getStudyProgram() != null ? b.getStudyProgram() : "";
            if (progA.isEmpty() && progB.isEmpty()) {}
            else if (progA.isEmpty()) return 1;
            else if (progB.isEmpty()) return -1;
            else { int c = progA.compareTo(progB); if (c != 0) return c; }

            String levA = a.getCourseLevel() != null ? a.getCourseLevel() : "";
            String levB = b.getCourseLevel() != null ? b.getCourseLevel() : "";
            if (levA.isEmpty() && levB.isEmpty()) {}
            else if (levA.isEmpty()) return 1;
            else if (levB.isEmpty()) return -1;
            else { int c = levA.compareTo(levB); if (c != 0) return c; }

            return 0;
        });

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, List<TestDate>> testDatesByCourseRunId = new HashMap<>();
        Map<Long, Integer> registrationCounts = new HashMap<>();
        for (CourseRun run : allRuns) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
            testDatesByCourseRunId.put(run.getId(), testDates);
            for (TestDate td : testDates) {
                registrationCounts.put(td.getId(), testRegistrationRepository.findByTestDateWithDetails(td).size());
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", allRuns);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDatesByCourseRunId", testDatesByCourseRunId);
        model.addAttribute("registrationCounts", registrationCounts);
        model.addAttribute("statusFilter", status != null ? status : "All");
        model.addAttribute("scopeFilter", scope != null ? scope : "all-runs");
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course runs create – GET (form)
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String newCourseRunForm(@PathVariable String slug,
                                   @AuthenticationPrincipal UserDetails principal,
                                   Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<User> instructorCandidates = getInstructorCandidates(course, null);
        CourseRunForm form = new CourseRunForm();

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("currentRun", form);
        model.addAttribute("studyPrograms", Arrays.asList("BIF", "BWI"));
        model.addAttribute("courseLevels", Arrays.asList("PRO-1", "PRO-2"));
        model.addAttribute("instructorCandidates", instructorCandidates);
        model.addAttribute("isEdit", false);
        model.addAttribute("statuses", List.of(
            Map.entry("Active", "active"),
            Map.entry("Completed", "completed"),
            Map.entry("Demo", "demo")
        ));
        model.addAttribute("currentUser", user);
        return "courses/manage_course_run_edit";
    }

    // =========================================================================
    // Course runs create – POST (submit)
    // =========================================================================

    @PostMapping("/courseruns/new")
    public String createCourseRun(@PathVariable String slug,
                                  @ModelAttribute("currentRun") CourseRunForm form,
                                  BindingResult bindingResult,
                                  Model model,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        String semesterError = validateSemester(form.semester(), form.status(), true);
        if (semesterError != null) {
            bindingResult.rejectValue("semester", "invalid.semester", semesterError);
        }

        if (bindingResult.hasErrors()) {
            List<User> instructorCandidates = getInstructorCandidates(course, null);
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("studyPrograms", Arrays.asList("BIF", "BWI"));
            model.addAttribute("courseLevels", Arrays.asList("PRO-1", "PRO-2"));
            model.addAttribute("instructorCandidates", instructorCandidates);
            model.addAttribute("statuses", List.of(
                Map.entry("Active", "active"),
                Map.entry("Completed", "completed"),
                Map.entry("Demo", "demo")
            ));
            model.addAttribute("isEdit", false);
            model.addAttribute("currentUser", user);
            return "courses/manage_course_run_edit";
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(form.title() != null ? form.title() : "");
        run.setSemester(form.semester());
        run.setStudyProgram(form.studyProgram());
        run.setCourseLevel(form.courseLevel());
        String statusVal = form.status() != null && !form.status().isBlank() ? form.status() : "active";
        run.setStatus(statusVal);
        if (form.instructorId() != null) {
            User instr = userRepository.findById(form.instructorId()).orElse(null);
            if (instr != null) run.setInstructor(instr);
        }
        run.setStartDate(form.startDate());
        run.setEndDate(form.endDate());
        run.setWeeks(form.weeks() > 0 ? form.weeks() : 12);
        run.setExcludedWeeks(form.excludedWeeks() != null && !form.excludedWeeks().isBlank() ? form.excludedWeeks() : "[]");
        run.setTestDateCount(form.testDateCount() > 0 ? form.testDateCount() : 6);

        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course runs edit – GET (form)
    // =========================================================================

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

        List<User> instructorCandidates = getInstructorCandidates(course, run);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("currentRun", fromCourseRun(run));
        model.addAttribute("studyPrograms", Arrays.asList("BIF", "BWI"));
        model.addAttribute("courseLevels", Arrays.asList("PRO-1", "PRO-2"));
        model.addAttribute("instructorCandidates", instructorCandidates);
        model.addAttribute("isEdit", true);
        model.addAttribute("statuses", List.of(
            Map.entry("Active", "active"),
            Map.entry("Completed", "completed"),
            Map.entry("Demo", "demo")
        ));
        model.addAttribute("currentUser", user);
        return "courses/manage_course_run_edit";
    }

    // =========================================================================
    // Course runs edit – POST (submit)
    // =========================================================================

    @PostMapping("/courseruns/{id}/edit")
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @ModelAttribute("currentRun") CourseRunForm form,
                                  BindingResult bindingResult,
                                  Model model,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun existingRun = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        boolean demoAllowsInvalidFormat = "demo".equalsIgnoreCase(existingRun.getStatus());
        String semesterError = validateSemester(form.semester(), form.status(), demoAllowsInvalidFormat);
        if (semesterError != null) {
            bindingResult.rejectValue("semester", "invalid.semester", semesterError);
        }

        if (bindingResult.hasErrors()) {
            List<User> instructorCandidates = getInstructorCandidates(course, existingRun);
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("studyPrograms", Arrays.asList("BIF", "BWI"));
            model.addAttribute("courseLevels", Arrays.asList("PRO-1", "PRO-2"));
            model.addAttribute("instructorCandidates", instructorCandidates);
            model.addAttribute("statuses", List.of(
                Map.entry("Active", "active"),
                Map.entry("Completed", "completed"),
                Map.entry("Demo", "demo")
            ));
            model.addAttribute("isEdit", true);
            model.addAttribute("currentUser", user);
            return "courses/manage_course_run_edit";
        }

        existingRun.setTitle(form.title() != null ? form.title() : "");
        existingRun.setSemester(form.semester());
        existingRun.setStudyProgram(form.studyProgram());
        existingRun.setCourseLevel(form.courseLevel());
        String statusVal = form.status() != null && !form.status().isBlank() ? form.status() : "active";
        existingRun.setStatus(statusVal);
        if (form.instructorId() != null) {
            User instr = userRepository.findById(form.instructorId()).orElse(null);
            if (instr != null) existingRun.setInstructor(instr);
        } else {
            existingRun.setInstructor(null);
        }
        existingRun.setStartDate(form.startDate());
        existingRun.setEndDate(form.endDate());
        existingRun.setWeeks(form.weeks() > 0 ? form.weeks() : 12);
        existingRun.setExcludedWeeks(form.excludedWeeks() != null && !form.excludedWeeks().isBlank() ? form.excludedWeeks() : "[]");
        existingRun.setTestDateCount(form.testDateCount() > 0 ? form.testDateCount() : 6);

        courseRunRepository.save(existingRun);

        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Instructor candidates helper
    // =========================================================================

    private List<User> getInstructorCandidates(Course course, CourseRun currentRun) {
        Set<Long> seen = new HashSet<>();
        List<User> candidates = new ArrayList<>();

        // Add all staff users first
        List<User> allUsers = userRepository.findAll();
        for (User u : allUsers) {
            if (u.isStaff() && !seen.contains(u.getId())) {
                seen.add(u.getId());
                candidates.add(u);
            }
        }

        // Add course instructors that are not already in the list
        List<CourseUser> courseInstructors = courseUserRepository.findByCourse(course);
        for (CourseUser cu : courseInstructors) {
            if (cu.isInstructor() && !seen.contains(cu.getUser().getId())) {
                seen.add(cu.getUser().getId());
                candidates.add(cu.getUser());
            }
        }

        // Ensure current instructor is included if run has one
        if (currentRun != null && currentRun.getInstructor() != null) {
            boolean found = candidates.stream().anyMatch(u -> u.equals(currentRun.getInstructor()));
            if (!found) seen.add(currentRun.getInstructor().getId());
        }

        return candidates;
    }

    // =========================================================================
    // Validation helper
    // =========================================================================

    private String validateSemester(String semester, String status, boolean demoAllowsInvalidFormat) {
        if (semester != null && !semester.isBlank()) {
            if (!demoAllowsInvalidFormat) {
                if (!semester.matches("^[0-9]{4}-(SS|WS)$")) {
                    return "Semester must look like 2026-WS or 2026-SS.";
                }
            }
        }
        return null;
    }

    // =========================================================================
    // DTO for form submission / display
    // =========================================================================

    public record CourseRunForm(
        String title,
        String semester,
        String studyProgram,
        String courseLevel,
        Long instructorId,
        String status,
        LocalDate startDate,
        LocalDate endDate,
        Integer weeks,
        String excludedWeeks,
        Integer testDateCount
    ) {
        public CourseRunForm() {
            this(null, null, null, null, null, "active", null, null, 12, "[]", 6);
        }
    }

    /** Helper to convert an entity → DTO for the form */
    private static CourseRunForm fromCourseRun(CourseRun run) {
        return new CourseRunForm(
            run.getTitle(),
            run.getSemester(),
            run.getStudyProgram(),
            run.getCourseLevel(),
            run.getInstructor() != null ? run.getInstructor().getId() : null,
            run.getStatus() != null && !run.getStatus().isBlank() ? run.getStatus() : "active",
            run.getStartDate(),
            run.getEndDate(),
            run.getWeeks() > 0 ? run.getWeeks() : 12,
            run.getExcludedWeeks() != null && !run.getExcludedWeeks().isBlank() ? run.getExcludedWeeks() : "[]",
            run.getTestDateCount() > 0 ? run.getTestDateCount() : 6
        );
    }

    // =========================================================================
    // Course run schedule (reached under /courseruns/{id}/schedule)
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

    /** Alias: /courseruns/{id}/testdates maps to the same page */
    @GetMapping("/courseruns/{id}/testdates")
    public String courseRunTestDates(@PathVariable String slug,
                                     @PathVariable Long id,
                                     @AuthenticationPrincipal UserDetails principal,
                                     Model model) {
        return courseRunSchedule(slug, id, principal, model);
    }

    // =========================================================================
    // Test date creation – GET (form)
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

    // =========================================================================
    // Test date creation – POST (submit)
    // =========================================================================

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
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/schedule";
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
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);
        Set<Long> validRegistrationIds = new HashSet<>();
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

            String scoreStr = params.get(prefix + "score");
            if (scoreStr != null && !scoreStr.isBlank()) {
                try {
                    double scoreVal = Double.parseDouble(scoreStr.trim());
                    if (scoreVal < 0 || scoreVal > 100) {
                        redirectAttributes.addFlashAttribute("errorMessage",
                                "Score must be between 0 and 100. Value '" + scoreStr.trim() + "' was rejected.");
                        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
                    }
                    result.setScore(scoreVal);
                } catch (NumberFormatException e) {
                    redirectAttributes.addFlashAttribute("errorMessage",
                            "'" + scoreStr.trim() + "' is not a valid number. Please enter a numeric value.");
                    return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
                }
            } else {
                result.setScore(null);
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
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
