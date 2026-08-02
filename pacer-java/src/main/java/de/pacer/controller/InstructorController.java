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

    /**
     * Sort runs: semester descending (nulls last), then study program ascending,
     * then course level ascending.
     */
    private void sortByIdentity(List<CourseRun> runs) {
        runs.sort((a, b) -> {
            // Semester descending, nulls last
            if (a.getSemester() == null && b.getSemester() != null) return 1;
            if (a.getSemester() != null && b.getSemester() == null) return -1;
            if (a.getSemester() != null && b.getSemester() != null) {
                int cmp = b.getSemester().compareTo(a.getSemester()); // descending
                if (cmp != 0) return cmp;
            }
            // Study program ascending, nulls last
            if (a.getStudyProgram() == null && b.getStudyProgram() != null) return 1;
            if (a.getStudyProgram() != null && b.getStudyProgram() == null) return -1;
            if (a.getStudyProgram() != null && b.getStudyProgram() != null) {
                int cmp = a.getStudyProgram().compareTo(b.getStudyProgram());
                if (cmp != 0) return cmp;
            }
            // Course level ascending, nulls last
            if (a.getCourseLevel() == null && b.getCourseLevel() != null) return 1;
            if (a.getCourseLevel() != null && b.getCourseLevel() == null) return -1;
            if (a.getCourseLevel() != null && b.getCourseLevel() != null) {
                return a.getCourseLevel().compareTo(b.getCourseLevel());
            }
            return 0;
        });
    }

    /**
     * Collect every staff user and every instructor of the given course into a
     * deduplicated set, sorted by username. The run's currently assigned
     * instructor is always included.
     */
    private List<User> collectInstructorCandidates(Course course, User currentInstructor) {
        Set<Long> seen = new HashSet<>();
        List<User> candidates = new ArrayList<>();

        // Staff users first
        for (User u : userRepository.findStaffUsers()) {
            if (seen.add(u.getId())) {
                candidates.add(u);
            }
        }

        // Course instructors
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            User u = cu.getUser();
            if (seen.add(u.getId())) {
                candidates.add(u);
            }
        }

        // Currently assigned instructor (always include)
        if (currentInstructor != null && seen.add(currentInstructor.getId())) {
            candidates.add(currentInstructor);
        }

        // Sort by username for consistent ordering
        candidates.sort(Comparator.comparing(User::getUsername));
        return candidates;
    }

    /** Parse instructor string (user id) and set on the run. */
    private void setInstructor(CourseRun run, String instructorStr) {
        if (instructorStr != null && !instructorStr.isBlank()) {
            try {
                Long instructorId = Long.parseLong(instructorStr.trim());
                userRepository.findById(instructorId).ifPresent(run::setInstructor);
            } catch (NumberFormatException ignored) {}
        } else {
            run.setInstructor(null);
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
    // Course runs — list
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

        // Determine which runs to show
        List<CourseRun> runs;
        if ("active".equals(status)) {
            runs = courseRunRepository.findByCourseAndStatus(course, "active");
        } else if ("completed".equals(status)) {
            runs = courseRunRepository.findByCourseAndStatus(course, "completed");
        } else if ("demo".equals(status)) {
            runs = courseRunRepository.findByCourseAndStatus(course, "demo");
        } else {
            // Default: all statuses
            runs = courseRunRepository.findByCourseFetchAll(course);
        }
        sortByIdentity(runs);

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            testDateCounts.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("selectedStatus", status != null ? status : "all");
        model.addAttribute("selectedScope", scope != null ? scope : "all");
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course runs — create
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
        run.setCourse(course);
        run.setStatus("active");
        run.setWeeks(12);
        run.setExcludedWeeks("[]");
        run.setTestDateCount(6);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructorCandidates", collectInstructorCandidates(course, null));
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/new")
    @Transactional
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false, defaultValue = "") String semester,
                                  @RequestParam(name = "study_program", required = false) String studyProgram,
                                  @RequestParam(name = "course_level", required = false) String courseLevel,
                                  @RequestParam(required = false) String instructor,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam(name = "start_date") String startDate,
                                  @RequestParam(name = "end_date") String endDate,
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

        // Validate semester format (unless Demo status)
        if (!"demo".equals(status)) {
            if (!semester.isBlank() && !SEMESTER_PATTERN.matcher(semester).matches()) {
                return createCourseRunFormWithErrors(slug, principal, model, redirectAttributes,
                        "Semester must look like 2026-WS or 2026-SS.",
                        title, semester, studyProgram, courseLevel, instructor, status,
                        startDate, endDate, weeks, excludedWeeks, testDateCount);
            }
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title.trim());
        run.setSemester(semester.isBlank() ? null : semester.trim());
        run.setStudyProgram(studyProgram != null && !studyProgram.isBlank() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isBlank() ? courseLevel : null);
        setInstructor(run, instructor);
        run.setStatus(status);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks != null ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount);

        courseRunRepository.save(run);

        // Reload and render the list directly to avoid any redirect issues
        List<CourseRun> runs = courseRunRepository.findByCourseFetchAll(course);
        sortByIdentity(runs);

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        for (CourseRun cr : runs) {
            enrollmentCounts.put(cr.getId(), courseRunEnrollmentRepository.countByCourseRun(cr));
            testDateCounts.put(cr.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(cr).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("selectedStatus", "all");
        model.addAttribute("selectedScope", "all");
        model.addAttribute("currentUser", user);
        model.addAttribute("successMessage", "Course run created.");
        return "courses/manage_course_runs";
    }

    private String createCourseRunFormWithErrors(String slug, UserDetails principal, Model model,
                                                  RedirectAttributes redirectAttributes,
                                                  String errorMessage,
                                                  String title, String semester, String studyProgram,
                                                  String courseLevel, String instructor, String status,
                                                  String startDate, String endDate,
                                                  int weeks, String excludedWeeks, int testDateCount) {
        // On validation error, re-render the form with the submitted values.
        Course course = resolveCourse(slug);
        User user = resolveUser(principal);
        CourseContext ctx = buildContext(user, course);

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(semester.isBlank() ? null : semester);
        run.setStudyProgram(studyProgram != null && !studyProgram.isBlank() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isBlank() ? courseLevel : null);
        setInstructor(run, instructor);
        run.setStatus(status);
        try { run.setStartDate(LocalDate.parse(startDate)); } catch (Exception ignored) {}
        try { run.setEndDate(LocalDate.parse(endDate)); } catch (Exception ignored) {}
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks != null ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructorCandidates", collectInstructorCandidates(course, run.getInstructor()));
        model.addAttribute("currentUser", user);
        model.addAttribute("errorMessage", errorMessage);
        return "courses/course_run_form";
    }

    // =========================================================================
    // Course runs — edit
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

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructorCandidates", collectInstructorCandidates(course, run.getInstructor()));
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/{id}/edit")
    @Transactional
    public String editCourseRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @RequestParam String title,
                                @RequestParam(required = false, defaultValue = "") String semester,
                                @RequestParam(name = "study_program", required = false) String studyProgram,
                                @RequestParam(name = "course_level", required = false) String courseLevel,
                                @RequestParam(required = false) String instructor,
                                @RequestParam(defaultValue = "active") String status,
                                @RequestParam(name = "start_date") String startDate,
                                @RequestParam(name = "end_date") String endDate,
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

        // Validate semester format (unless Demo status)
        if (!"demo".equals(status)) {
            if (!semester.isBlank() && !SEMESTER_PATTERN.matcher(semester).matches()) {
                return editCourseRunFormWithErrors(slug, principal, model, run, id,
                        "Semester must look like 2026-WS or 2026-SS.",
                        title, semester, studyProgram, courseLevel, instructor, status,
                        startDate, endDate, weeks, excludedWeeks, testDateCount);
            }
        }

        run.setTitle(title.trim());
        run.setSemester(semester.isBlank() ? null : semester.trim());
        run.setStudyProgram(studyProgram != null && !studyProgram.isBlank() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isBlank() ? courseLevel : null);
        setInstructor(run, instructor);
        run.setStatus(status);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks != null ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount);

        courseRunRepository.save(run);

        // Reload and render the list directly to avoid any redirect issues
        List<CourseRun> runs = courseRunRepository.findByCourseFetchAll(course);
        sortByIdentity(runs);

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        for (CourseRun cr : runs) {
            enrollmentCounts.put(cr.getId(), courseRunEnrollmentRepository.countByCourseRun(cr));
            testDateCounts.put(cr.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(cr).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("selectedStatus", "all");
        model.addAttribute("selectedScope", "all");
        model.addAttribute("currentUser", user);
        model.addAttribute("successMessage", "Course run updated.");
        return "courses/manage_course_runs";
    }

    private String editCourseRunFormWithErrors(String slug, UserDetails principal, Model model,
                                                CourseRun run, Long id, String errorMessage,
                                                String title, String semester, String studyProgram,
                                                String courseLevel, String instructor, String status,
                                                String startDate, String endDate,
                                                int weeks, String excludedWeeks, int testDateCount) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);

        run.setTitle(title);
        run.setSemester(semester.isBlank() ? null : semester);
        run.setStudyProgram(studyProgram != null && !studyProgram.isBlank() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isBlank() ? courseLevel : null);
        setInstructor(run, instructor);
        run.setStatus(status);
        try { run.setStartDate(LocalDate.parse(startDate)); } catch (Exception ignored) {}
        try { run.setEndDate(LocalDate.parse(endDate)); } catch (Exception ignored) {}
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks != null ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("runId", id);
        model.addAttribute("instructorCandidates", collectInstructorCandidates(course, run.getInstructor()));
        model.addAttribute("currentUser", user);
        model.addAttribute("errorMessage", errorMessage);
        return "courses/course_run_form";
    }

    // =========================================================================
    // Course runs — test dates page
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
    // Course runs — schedule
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
    // Test date creation (used by both list and test-dates page)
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
        writer.println("Name,Email,Test,Registered At,Attended,Percentage,Passed");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");
        for (TestRegistration reg : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(reg).orElse(null);
            writer.printf("%s,%s,%s,%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    reg.getRegisteredAt().format(fmt),
                    result != null ? (result.isAttended() ? "Yes" : "No") : "",
                    result != null && result.getPercentage() != null ? result.getPercentage() : "",
                    result != null && result.getPassed() != null ? (result.getPassed() ? "Passed" : "Failed") : "");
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

        // Validate all percentage inputs first
        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            if (attendedStr == null) continue;

            String percentageStr = params.get(prefix + "percentage");
            if (percentageStr != null && !percentageStr.isBlank()) {
                try {
                    double value = Double.parseDouble(percentageStr.trim());
                    if (value < 0 || value > 100) {
                        redirectAttributes.addFlashAttribute("errorMessage",
                                "Score must be between 0 and 100. '" + percentageStr.trim() + "' is out of range.");
                        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
                    }
                } catch (NumberFormatException e) {
                    redirectAttributes.addFlashAttribute("errorMessage",
                            "'" + percentageStr.trim() + "' is not a valid number.");
                    return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
                }
            }
        }

        // All validation passed — save results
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
                    result.setPercentage(Double.parseDouble(percentageStr.trim()));
                } catch (NumberFormatException ignored) {}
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

        redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
