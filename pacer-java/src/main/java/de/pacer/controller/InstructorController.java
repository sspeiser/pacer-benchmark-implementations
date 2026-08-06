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

    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");
    private static final Set<String> ALLOWED_STUDY_PROGRAMS = Set.of("BIF", "BWI");
    private static final Set<String> ALLOWED_COURSE_LEVELS = Set.of("PRO-1", "PRO-2");
    private static final Set<String> ALLOWED_STATUSES = Set.of("active", "completed", "demo");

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

    /** Collect the union of staff users and course instructors. */
    private List<User> collectInstructorCandidates(User currentUser, Course course) {
        Set<User> candidates = new LinkedHashSet<>();
        // All staff users (including superusers)
        List<User> allUsers = userRepository.findAll();
        for (User u : allUsers) {
            if (u.isStaff()) {
                candidates.add(u);
            }
        }
        // All course instructors
        List<CourseUser> instructorCourseUsers = courseUserRepository.findInstructorsByCourse(course);
        for (CourseUser cu : instructorCourseUsers) {
            User u = cu.getUser();
            if (userRepository.findById(u.getId()).isPresent()) {
                candidates.add(userRepository.findById(u.getId()).get());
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

        List<CourseRun> runs;
        String appliedStatus = (status != null && !status.isBlank()) ? status : null;
        String appliedScope = (scope != null && !scope.isBlank()) ? scope : "all";

        if ("my".equals(appliedScope)) {
            // My runs: filter by current user as instructor
            if (appliedStatus != null) {
                runs = courseRunRepository.findByCourseAndInstructorAndStatusOrdered(course, user, appliedStatus);
            } else {
                runs = courseRunRepository.findByCourseAndInstructorOrdered(course, user);
            }
        } else {
            // All runs (default)
            if (appliedStatus != null) {
                runs = courseRunRepository.findByCourseAndStatusWithInstructorOrdered(course, appliedStatus);
            } else {
                runs = courseRunRepository.findByCourseWithInstructorOrdered(course);
            }
        }

        // Preload enrollment counts and test date counts per run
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
        model.addAttribute("filterStatus", appliedStatus != null ? appliedStatus : "all");
        model.addAttribute("filterScope", appliedScope);
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course runs — create (spec 002)
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String newCourseRunForm(@PathVariable String slug,
                                   @AuthenticationPrincipal UserDetails principal,
                                   Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<User> instructorCandidates = collectInstructorCandidates(user, course);

        CourseRun run = new CourseRun();

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructors", instructorCandidates);
        model.addAttribute("studyPrograms", new ArrayList<>(ALLOWED_STUDY_PROGRAMS));
        model.addAttribute("courseLevels", new ArrayList<>(ALLOWED_COURSE_LEVELS));
        model.addAttribute("statuses", new ArrayList<>(ALLOWED_STATUSES.stream()
                .map(s -> s.substring(0, 1).toUpperCase() + s.substring(1)).collect(Collectors.toList())));
        model.addAttribute("currentUser", user);
        return "courses/courserun_form";
    }

    @PostMapping("/courseruns/new")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String studyProgram,
                                  @RequestParam(required = false) String courseLevel,
                                  @RequestParam(required = false) Long instructorId,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam String startDate,
                                  @RequestParam String endDate,
                                  @RequestParam(defaultValue = "12") int weeks,
                                  @RequestParam(required = false) List<Integer> excludedWeeks,
                                  @RequestParam(defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Validate status
        String normalizedStatus = status.toLowerCase().trim();
        if (!ALLOWED_STATUSES.contains(normalizedStatus)) {
            redirectAttributes.addFlashAttribute("errorMessage", "Invalid status: " + status);
            return "redirect:/courses/" + slug + "/instructor/courseruns/new";
        }

        // Validate semester format (unless Demo)
        if (!"demo".equals(normalizedStatus) && semester != null && !semester.isBlank()) {
            if (!SEMESTER_PATTERN.matcher(semester.trim()).matches()) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "Semester must look like 2026-WS or 2026-SS.");
                return "redirect:/courses/" + slug + "/instructor/courseruns/new";
            }
        }

        // Validate study program
        if (studyProgram != null && !studyProgram.isBlank() && !ALLOWED_STUDY_PROGRAMS.contains(studyProgram.trim())) {
            redirectAttributes.addFlashAttribute("errorMessage", "Invalid study program.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/new";
        }

        // Validate course level
        if (courseLevel != null && !courseLevel.isBlank() && !ALLOWED_COURSE_LEVELS.contains(courseLevel.trim())) {
            redirectAttributes.addFlashAttribute("errorMessage", "Invalid course level.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/new";
        }

        // Validate dates
        try {
            LocalDate start = LocalDate.parse(startDate);
            LocalDate end = LocalDate.parse(endDate);
            if (!end.isAfter(start)) {
                redirectAttributes.addFlashAttribute("errorMessage", "End date must be after start date.");
                return "redirect:/courses/" + slug + "/instructor/courseruns/new";
            }
        } catch (Exception e) {
            redirectAttributes.addFlashAttribute("errorMessage", "Invalid date format.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/new";
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title.trim());
        if (semester != null && !semester.isBlank()) {
            run.setSemester(semester.trim());
        }
        if (studyProgram != null && !studyProgram.isBlank()) {
            run.setStudyProgram(studyProgram.trim());
        }
        if (courseLevel != null && !courseLevel.isBlank()) {
            run.setCourseLevel(courseLevel.trim());
        }
        if (instructorId != null) {
            User instructor = userRepository.findById(instructorId).orElse(null);
            run.setInstructor(instructor);
        }
        run.setStatus(normalizedStatus);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        if (excludedWeeks != null && !excludedWeeks.isEmpty()) {
            // Convert to JSON array string
            StringBuilder sb = new StringBuilder("[");
            for (int i = 0; i < excludedWeeks.size(); i++) {
                if (i > 0) sb.append(",");
                sb.append(excludedWeeks.get(i));
            }
            sb.append("]");
            run.setExcludedWeeks(sb.toString());
        } else {
            run.setExcludedWeeks("[]");
        }
        run.setTestDateCount(testDateCount);

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course runs — edit (spec 002)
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

        List<User> instructorCandidates = collectInstructorCandidates(user, course);
        // Ensure current instructor is in the list even if not staff/course-instructor
        if (run.getInstructor() != null) {
            boolean found = instructorCandidates.stream().anyMatch(u -> u.getId().equals(run.getInstructor().getId()));
            if (!found) {
                userRepository.findById(run.getInstructor().getId()).ifPresent(instructorCandidates::add);
            }
        }

        // Parse excluded weeks from JSON
        List<Integer> parsedExcludedWeeks = parseExcludedWeeks(run.getExcludedWeeks());

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructors", instructorCandidates);
        model.addAttribute("studyPrograms", new ArrayList<>(ALLOWED_STUDY_PROGRAMS));
        model.addAttribute("courseLevels", new ArrayList<>(ALLOWED_COURSE_LEVELS));
        model.addAttribute("statuses", new ArrayList<>(ALLOWED_STATUSES.stream()
                .map(s -> s.substring(0, 1).toUpperCase() + s.substring(1)).collect(Collectors.toList())));
        model.addAttribute("excludedWeeksList", parsedExcludedWeeks);
        model.addAttribute("currentUser", user);
        return "courses/courserun_edit";
    }

    @PostMapping("/courseruns/{id}/edit")
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String studyProgram,
                                  @RequestParam(required = false) String courseLevel,
                                  @RequestParam(required = false) Long instructorId,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam String startDate,
                                  @RequestParam String endDate,
                                  @RequestParam(defaultValue = "12") int weeks,
                                  @RequestParam(required = false) List<Integer> excludedWeeks,
                                  @RequestParam(defaultValue = "6") int testDateCount,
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

        // Validate status
        String normalizedStatus = status.toLowerCase().trim();
        if (!ALLOWED_STATUSES.contains(normalizedStatus)) {
            return populateEditForm(model, run, slug, user, course, ctx, "Invalid status: " + status);
        }

        // Validate semester format (unless Demo)
        if (!"demo".equals(normalizedStatus) && semester != null && !semester.isBlank()) {
            if (!SEMESTER_PATTERN.matcher(semester.trim()).matches()) {
                return populateEditForm(model, run, slug, user, course, ctx,
                        "Semester must look like 2026-WS or 2026-SS.");
            }
        }

        // Validate dates
        try {
            LocalDate start = LocalDate.parse(startDate);
            LocalDate end = LocalDate.parse(endDate);
            if (!end.isAfter(start)) {
                return populateEditForm(model, run, slug, user, course, ctx, "End date must be after start date.");
            }
        } catch (Exception e) {
            return populateEditForm(model, run, slug, user, course, ctx, "Invalid date format.");
        }

        run.setTitle(title.trim());
        if (semester != null && !semester.isBlank()) {
            run.setSemester(semester.trim());
        } else {
            run.setSemester(null);
        }
        if (studyProgram != null && !studyProgram.isBlank()) {
            run.setStudyProgram(studyProgram.trim());
        } else {
            run.setStudyProgram(null);
        }
        if (courseLevel != null && !courseLevel.isBlank()) {
            run.setCourseLevel(courseLevel.trim());
        } else {
            run.setCourseLevel(null);
        }

        // Handle instructor: empty string means clear the assignment
        if (instructorId != null && instructorId > 0) {
            User instructor = userRepository.findById(instructorId).orElse(null);
            run.setInstructor(instructor);
        } else {
            run.setInstructor(null);
        }

        run.setStatus(normalizedStatus);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        if (excludedWeeks != null && !excludedWeeks.isEmpty()) {
            StringBuilder sb = new StringBuilder("[");
            for (int i = 0; i < excludedWeeks.size(); i++) {
                if (i > 0) sb.append(",");
                sb.append(excludedWeeks.get(i));
            }
            sb.append("]");
            run.setExcludedWeeks(sb.toString());
        } else {
            run.setExcludedWeeks("[]");
        }
        run.setTestDateCount(testDateCount);

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    private String populateEditForm(Model model, CourseRun run, String slug, User user, Course course,
                                    CourseContext ctx, String errorMessage) {
        List<User> instructorCandidates = collectInstructorCandidates(user, course);
        if (run.getInstructor() != null) {
            boolean found = instructorCandidates.stream().anyMatch(u -> u.getId().equals(run.getInstructor().getId()));
            if (!found) {
                userRepository.findById(run.getInstructor().getId()).ifPresent(instructorCandidates::add);
            }
        }
        List<Integer> parsedExcludedWeeks = parseExcludedWeeks(run.getExcludedWeeks());
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructors", instructorCandidates);
        model.addAttribute("studyPrograms", new ArrayList<>(ALLOWED_STUDY_PROGRAMS));
        model.addAttribute("courseLevels", new ArrayList<>(ALLOWED_COURSE_LEVELS));
        model.addAttribute("statuses", new ArrayList<>(ALLOWED_STATUSES.stream()
                .map(s -> s.substring(0, 1).toUpperCase() + s.substring(1)).collect(Collectors.toList())));
        model.addAttribute("excludedWeeksList", parsedExcludedWeeks);
        model.addAttribute("currentUser", user);
        model.addAttribute("errorMessage", errorMessage);
        return "courses/courserun_edit";
    }

    /** Parse JSON array of integers like "[2,5]" into a List<Integer>. */
    private List<Integer> parseExcludedWeeks(String json) {
        if (json == null || json.isBlank() || "[]".equals(json)) return Collections.emptyList();
        List<Integer> result = new ArrayList<>();
        String inner = json.replaceAll("[\\[\\]]", "").trim();
        for (String token : inner.split(",")) {
            try {
                result.add(Integer.parseInt(token.trim()));
            } catch (NumberFormatException ignored) {}
        }
        return result;
    }

    // =========================================================================
    // Course runs — test dates page (relocated to run's address per spec 002 R7)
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
    // Course runs — schedule (already existed, unchanged)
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
    // Test date creation (relocated to run's address per spec 002 R7)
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
                                  @RequestParam String firstDate,
                                  @RequestParam String firstTime,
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
    // Export test date registrations (relocated to run's address per spec 002 R7)
    // =========================================================================

    @GetMapping("/courseruns/{id}/testdates/{testDateId}/export")
    public void exportTestDate(@PathVariable String slug,
                               @PathVariable Long id,
                               @PathVariable Long testDateId,
                               @AuthenticationPrincipal UserDetails principal,
                               HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        TestDate testDate = testDateRepository.findWithCourseRunById(testDateId)
                .filter(td -> td.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        response.setContentType("text/csv");
        String filename = "testdate_" + testDateId + "_registrations.csv";
        response.setHeader("Content-Disposition", "attachment; filename=\"" + filename + "\"");
        PrintWriter writer = response.getWriter();
        writer.println("Name,Email,Test,Attended,Percentage Score,Passed,Notes,Registered At");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");

        for (TestRegistration reg : registrations) {
            var resultOpt = testResultRepository.findByTestRegistration(reg);
            TestResult res;
            String attendedStr, pctStr, passedStr, notesStr;
            if (resultOpt.isPresent()) {
                res = resultOpt.get();
                attendedStr = Boolean.toString(res.isAttended());
                pctStr = res.getPercentage() != null ? Double.toString(res.getPercentage()) : "";
                passedStr = res.getPassed() != null ? (res.getPassed() ? "Passed" : "Failed") : "";
                notesStr = escapeCsv(res.getNotes());
            } else {
                attendedStr = "";
                pctStr = "";
                passedStr = "";
                notesStr = "";
            }

            writer.printf("%s,%s,%s,%s,%s,%s,%s,%s%n",
                    escapeCsv(reg.getUser().getDisplayName()),
                    escapeCsv(reg.getUser().getEmail()),
                    escapeCsv(reg.getTest().getTitle()),
                    attendedStr, pctStr, passedStr, notesStr,
                    reg.getRegisteredAt().format(fmt));
        }
    }

    /** Escape a CSV field value by quoting if it contains special characters. */
    private String escapeCsv(String value) {
        if (value == null || !value.contains(",") && !value.contains("\"") && !value.contains("\n")) {
            return value != null ? value : "";
        }
        return "\"" + value.replace("\"", "\"\"") + "\"";
    }

    // =========================================================================
    // Record test results (relocated to run's address per spec 002 R7)
    // =========================================================================

    @GetMapping("/courseruns/{id}/testdates/{testDateId}/results")
    public String testResultsForm(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @PathVariable Long testDateId,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        TestDate testDate = testDateRepository.findWithCourseRunById(testDateId)
                .filter(td -> td.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);
        Map<Long, TestResult> resultByRegistrationId = new HashMap<>();
        for (TestRegistration reg : registrations) {
            testResultRepository.findByTestRegistration(reg).ifPresent(r -> resultByRegistrationId.put(reg.getId(), r));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    @PostMapping("/courseruns/{id}/testdates/{testDateId}/results")
    public String recordTestResults(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @PathVariable Long testDateId,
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

        TestDate testDate = testDateRepository.findWithCourseRunById(testDateId)
                .filter(td -> td.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);
        boolean valid = true;
        String validationError = null;
        Map<Long, TestResult> existingResults = new HashMap<>();

        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            if (attendedStr == null) continue;

            TestResult existing = testResultRepository.findByTestRegistration(reg).orElse(null);
            existingResults.put(reg.getId(), existing);

            // Validate percentage input (0-100)
            String pctStr = params.get(prefix + "percentage");
            if (pctStr != null && !pctStr.isBlank()) {
                try {
                    Double pct = Double.parseDouble(pctStr.trim());
                    if (pct < 0 || pct > 100) {
                        valid = false;
                        validationError = "Score must be between 0 and 100. Got " + pctStr.trim();
                        break;
                    }
                } catch (NumberFormatException e) {
                    valid = false;
                    validationError = "Invalid score value: " + pctStr.trim();
                    break;
                }
            }
        }

        if (!valid) {
            Map<Long, TestResult> resultByRegistrationId = new HashMap<>();
            for (TestRegistration reg : registrations) {
                testResultRepository.findByTestRegistration(reg).ifPresent(r -> resultByRegistrationId.put(reg.getId(), r));
            }
            // Re-read params to repopulate form values
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("run", run);
            model.addAttribute("testDate", testDate);
            model.addAttribute("registrations", registrations);
            model.addAttribute("results", resultByRegistrationId);
            model.addAttribute("currentUser", user);
            model.addAttribute("formParams", params);
            model.addAttribute("errorMessage", validationError);
            return "courses/record_test_results";
        }

        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            if (attendedStr == null) continue;

            TestResult result = existingResults.getOrDefault(reg.getId(), new TestResult());
            result.setTestRegistration(reg);
            result.setAttended("on".equals(attendedStr) || "true".equals(attendedStr));
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);

            String pctStr = params.get(prefix + "percentage");
            if (pctStr != null && !pctStr.isBlank()) {
                try {
                    result.setPercentage(Double.parseDouble(pctStr.trim()));
                } catch (NumberFormatException ignored) {
                    // already validated above, but set null on parse failure
                    result.setPercentage(null);
                }
            } else {
                // If no score provided, keep existing value or clear it
                if (existingResults.get(reg.getId()) == null) {
                    result.setPercentage(null);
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

        redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/testdates/" + testDateId + "/results";
    }
}
