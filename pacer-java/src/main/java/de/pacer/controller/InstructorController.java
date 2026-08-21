package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import de.pacer.service.ProgressService;
import de.pacer.web.CourseContext;
import de.pacer.web.dto.SittingRow;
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

    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");

    // A run may have no semester at all (it then keeps its "Needs review"
    // treatment and sorts last). An entered semester must match the format for
    // every status except Demo, where any value is accepted.
    private boolean semesterRejected(String semester, String status) {
        String value = semester.trim();
        if (value.isEmpty()) {
            return false;
        }
        if ("demo".equalsIgnoreCase(status)) {
            return false;
        }
        return !SEMESTER_PATTERN.matcher(value).matches();
    }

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
    private final UnitProgressRepository unitProgressRepository;
    private final ProgressService progressService;

    public InstructorController(CourseRepository courseRepository,
                                CourseUserRepository courseUserRepository,
                                CourseAccessRequestRepository accessRequestRepository,
                                UnitRepository unitRepository,
                                UnitProgressRepository unitProgressRepository,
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
        this.unitProgressRepository = unitProgressRepository;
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

    // Every staff user of the application plus every instructor of the course,
    // deduplicated and sorted by username. The run's currently assigned
    // instructor is always included, even if she has neither role.
    private List<User> instructorCandidates(Course course, User currentInstructor) {
        Set<Long> ids = new LinkedHashSet<>();
        for (User u : userRepository.findByIsStaffTrue()) {
            ids.add(u.getId());
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            ids.add(cu.getUser().getId());
        }
        if (currentInstructor != null) {
            ids.add(currentInstructor.getId());
        }
        Map<Long, User> byId = new HashMap<>();
        for (User u : userRepository.findAllById(ids)) {
            byId.put(u.getId(), u);
        }
        List<User> candidates = new ArrayList<>(byId.values());
        candidates.sort(Comparator.comparing(User::getUsername, Comparator.nullsLast(Comparator.naturalOrder())));
        return candidates;
    }

    private void applyRunFields(CourseRun run, Course course, String title, String semester,
                                String studyProgram, String courseLevel, Long instructorId,
                                String status, String startDate, String endDate, int weeks,
                                String excludedWeeks, int testDateCount) {
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(semester.isEmpty() ? null : semester);
        run.setStudyProgram(studyProgram);
        run.setCourseLevel(courseLevel);
        run.setInstructor(userRepository.findById(instructorId).orElse(null));
        run.setStatus(status.toLowerCase());
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeksToJson(excludedWeeks));
        run.setTestDateCount(testDateCount);
    }

    // Re-renders the create/edit form after a validation failure, keeping the
    // submitted values in the fields. `existing` is the run being edited, or
    // null on the create form.
    private String runFormRecreated(Model model, User user, Course course, CourseRun existing,
                                    String error, String title, String semester, String studyProgram,
                                    String courseLevel, Long instructorId, String status,
                                    String startDate, String endDate, int weeks,
                                    String excludedWeeks, int testDateCount) {
        CourseContext ctx = buildContext(user, course);
        CourseRun shown = existing != null ? existing : new CourseRun();
        shown.setTitle(title);
        shown.setSemester(semester);
        shown.setStudyProgram(studyProgram);
        shown.setCourseLevel(courseLevel);
        shown.setInstructor(userRepository.findById(instructorId).orElse(null));
        shown.setStatus(status.toLowerCase());
        if (existing == null) {
            shown.setStartDate(LocalDate.parse(startDate));
            shown.setEndDate(LocalDate.parse(endDate));
        }
        shown.setWeeks(weeks);
        shown.setTestDateCount(testDateCount);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", shown);
        model.addAttribute("candidates", instructorCandidates(course, shown.getInstructor()));
        model.addAttribute("excludedWeeksText", excludedWeeks);
        model.addAttribute("formError", error);
        model.addAttribute("currentUser", user);
        return existing != null ? "courses/edit_course_run" : "courses/create_course_run";
    }

    private String excludedWeeksToJson(String text) {
        if (text == null || text.isBlank()) {
            return "[]";
        }
        StringBuilder sb = new StringBuilder("[");
        boolean first = true;
        for (String part : text.split(",")) {
            String trimmed = part.trim();
            if (trimmed.isEmpty()) continue;
            try {
                int week = Integer.parseInt(trimmed);
                if (!first) sb.append(",");
                sb.append(week);
                first = false;
            } catch (NumberFormatException ignored) {
            }
        }
        return sb.append("]").toString();
    }

    private String excludedWeeksToText(String json) {
        if (json == null || json.isBlank()) {
            return "";
        }
        String inner = json.trim();
        if (inner.startsWith("[")) inner = inner.substring(1);
        if (inner.endsWith("]")) inner = inner.substring(0, inner.length() - 1);
        return inner.trim();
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
    // Participant detail (read-only)
    // =========================================================================

    @GetMapping({"/participants/{id}/detail", "/participants/{id}/detail/"})
    public String participantDetail(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        User student = userRepository.findById(id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Participant not found"));
        // Only a course participant has a detail page — nothing to point at for
        // a stranger or an instructor-only entry.
        CourseUser cu = courseUserRepository.findByUserAndCourse(student, course).orElse(null);
        if (cu == null || !cu.isParticipant()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Participant not found");
        }

        String pace = cu.getPace() != null ? cu.getPace() : "normal";
        // Exactly the figures the run overview shows for this participant.
        ProgressService.RunParticipantRow stats = progressService
                .getRunOverview(course, List.of(student), Map.of(student.getId(), pace)).get(0);

        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository
                .findByUserAndCourseId(student, course.getId());
        enrollments.sort(Comparator
                .comparing((CourseRunEnrollment e) -> e.getCourseRun().getStartDate())
                .thenComparingInt(CourseRunEnrollment::getSequence));

        List<UnitProgress> unitProgresses = unitProgressRepository
                .findByUserAndCourseIdFetchUnit(student, course.getId());
        unitProgresses.sort(Comparator.comparingInt(up -> up.getUnit().getRunningNumber()));
        List<UnitProgress> finishedUnits = new ArrayList<>();
        List<UnitProgress> inProgressUnits = new ArrayList<>();
        for (UnitProgress up : unitProgresses) {
            if (up.getFinishedAt() != null) {
                finishedUnits.add(up);
            } else if (up.getStartedAt() != null) {
                inProgressUnits.add(up);
            }
        }

        List<SittingRow> sittings = new ArrayList<>();
        for (TestRegistration tr : testRegistrationRepository.findWithTestByUserAndCourseId(student, course.getId())) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            sittings.add(new SittingRow(tr.getTest(), tr.getTestDate().getScheduledAt(), result));
        }
        sittings.sort(Comparator
                .comparing(SittingRow::testDate)
                .thenComparingInt(s -> s.test().getRunningNumber()));

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("student", student);
        model.addAttribute("pace", pace);
        model.addAttribute("stats", stats);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("finishedUnits", finishedUnits);
        model.addAttribute("inProgressUnits", inProgressUnits);
        model.addAttribute("sittings", sittings);
        model.addAttribute("currentUser", user);
        return "courses/participant_detail";
    }

    // =========================================================================
    // Course runs
    // =========================================================================

    @GetMapping({"/courseruns", "/courseruns/"})
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(name = "status", defaultValue = "all") String statusFilter,
                                 @RequestParam(name = "scope", defaultValue = "all") String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs = new ArrayList<>();
        for (CourseRun run : courseRunRepository.findByCourseWithInstructor(course)) {
            if (!"all".equals(statusFilter) && !statusFilter.equals(run.getStatus())) continue;
            if ("mine".equals(scope)
                    && (run.getInstructor() == null || !run.getInstructor().getId().equals(user.getId()))) {
                continue;
            }
            runs.add(run);
        }

        // Semester descending (unset last), then study program, then course level ascending.
        runs.sort(Comparator
                .comparing((CourseRun r) -> r.getSemester() == null ? "" : r.getSemester(),
                        Comparator.reverseOrder())
                .thenComparing(r -> r.getStudyProgram() == null ? "" : r.getStudyProgram())
                .thenComparing(r -> r.getCourseLevel() == null ? "" : r.getCourseLevel()));

        Map<Long, Long> testDateCounts = new HashMap<>();
        Map<Long, Long> enrollmentCounts = new HashMap<>();
        for (CourseRun run : runs) {
            testDateCounts.put(run.getId(),
                    (long) testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
            // Staff-role participants are never counted in a run's Enrolled total.
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countNonStaffByCourseRun(run));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("statusFilter", statusFilter);
        model.addAttribute("scope", scope);
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Create course run
    // =========================================================================

    @GetMapping({"/courseruns/new", "/courseruns/new/"})
    public String createRunForm(@PathVariable String slug,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun blank = new CourseRun();
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", blank);
        model.addAttribute("candidates", instructorCandidates(course, null));
        model.addAttribute("excludedWeeksText", "");
        model.addAttribute("currentUser", user);
        return "courses/create_course_run";
    }

    @PostMapping("/courseruns/new")
    public String createRun(@PathVariable String slug,
                            @RequestParam(name = "title", required = false, defaultValue = "") String title,
                            @RequestParam(name = "semester", required = false, defaultValue = "") String semester,
                            @RequestParam(name = "study_program") String studyProgram,
                            @RequestParam(name = "course_level") String courseLevel,
                            @RequestParam(name = "instructor") Long instructorId,
                            @RequestParam(name = "status", defaultValue = "active") String status,
                            @RequestParam(name = "start_date") String startDate,
                            @RequestParam(name = "end_date") String endDate,
                            @RequestParam(name = "weeks", defaultValue = "12") int weeks,
                            @RequestParam(name = "excluded_weeks", required = false, defaultValue = "") String excludedWeeks,
                            @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                            @AuthenticationPrincipal UserDetails principal,
                            Model model,
                            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        if (semesterRejected(semester, status)) {
            return runFormRecreated(model, user, course, null, "Semester must look like 2026-WS or 2026-SS.",
                    title, semester, studyProgram, courseLevel, instructorId, status,
                    startDate, endDate, weeks, excludedWeeks, testDateCount);
        }

        CourseRun run = new CourseRun();
        applyRunFields(run, course, title.trim(), semester.trim(), studyProgram, courseLevel,
                instructorId, status, startDate, endDate, weeks, excludedWeeks, testDateCount);
        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Edit course run
    // =========================================================================

    @GetMapping({"/courseruns/{id}/edit", "/courseruns/{id}/edit/"})
    public String editRunForm(@PathVariable String slug,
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
        model.addAttribute("candidates", instructorCandidates(course, run.getInstructor()));
        model.addAttribute("excludedWeeksText", excludedWeeksToText(run.getExcludedWeeks()));
        model.addAttribute("currentUser", user);
        return "courses/edit_course_run";
    }

    @PostMapping({"/courseruns/{id}/edit", "/courseruns/{id}/edit/"})
    public String editRun(@PathVariable String slug,
                          @PathVariable Long id,
                          @RequestParam(name = "title", required = false, defaultValue = "") String title,
                          @RequestParam(name = "semester", required = false, defaultValue = "") String semester,
                          @RequestParam(name = "study_program") String studyProgram,
                          @RequestParam(name = "course_level") String courseLevel,
                          @RequestParam(name = "instructor") Long instructorId,
                          @RequestParam(name = "status", defaultValue = "active") String status,
                          @RequestParam(name = "start_date") String startDate,
                          @RequestParam(name = "end_date") String endDate,
                          @RequestParam(name = "weeks", defaultValue = "12") int weeks,
                          @RequestParam(name = "excluded_weeks", required = false, defaultValue = "") String excludedWeeks,
                          @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                          @AuthenticationPrincipal UserDetails principal,
                          Model model,
                          RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (semesterRejected(semester, status)) {
            return runFormRecreated(model, user, course, run, "Semester must look like 2026-WS or 2026-SS.",
                    title, semester, studyProgram, courseLevel, instructorId, status,
                    startDate, endDate, weeks, excludedWeeks, testDateCount);
        }

        applyRunFields(run, course, title.trim(), semester.trim(), studyProgram, courseLevel,
                instructorId, status, startDate, endDate, weeks, excludedWeeks, testDateCount);
        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Run test dates page
    // =========================================================================

    @GetMapping({"/courseruns/{id}/testdates", "/courseruns/{id}/testdates/"})
    public String runTestDates(@PathVariable String slug,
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
        return "courses/course_run_test_dates";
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
    // Run overview
    // =========================================================================

    @GetMapping({"/courseruns/{id}/overview", "/courseruns/{id}/overview/"})
    public String runOverview(@PathVariable String slug,
                              @PathVariable Long id,
                              @RequestParam(required = false) String format,
                              @AuthenticationPrincipal UserDetails principal,
                              Model model,
                              HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Course run not found"));

        // Exactly the participants enrolled in this run — not the course-wide
        // roster. Staff-role users never appear on a run's overview.
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        List<User> participants = new ArrayList<>();
        for (CourseRunEnrollment enrollment : enrollments) {
            if (enrollment.getUser().isStaff()) continue;
            participants.add(enrollment.getUser());
        }

        Map<Long, String> paceByUserId = new HashMap<>();
        for (CourseUser cu : courseUserRepository.findByCourse(course)) {
            paceByUserId.put(cu.getUser().getId(), cu.getPace());
        }
        List<ProgressService.RunParticipantRow> rows = progressService.getRunOverview(course, participants, paceByUserId);
        List<ProgressService.NextTestSummaryRow> summary = progressService.buildNextTestSummary(course, rows);

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"overview_run_" + id + ".csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Units Completed,Total Units,Tests Completed,Total Tests,Test failures,Open failures,Days since last attended,Registered ahead,Status");
            for (ProgressService.RunParticipantRow row : rows) {
                writer.printf("%s,%s,%d,%d,%d,%d,%d,%s,%s,%s,%s%n",
                        csvField(row.user().getDisplayName()), csvField(row.user().getEmail()),
                        row.unitsCompleted(), row.totalUnits(),
                        row.testsCompleted(), row.totalTests(), row.testFailures(),
                        row.openFailures() == null ? "" : String.valueOf(row.openFailures()),
                        row.daysSinceLastAttended() == null ? "" : String.valueOf(row.daysSinceLastAttended()),
                        row.registeredAhead() ? "yes" : "no",
                        csvField(row.status().label()));
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("rows", rows);
        model.addAttribute("summary", summary);
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
    }

    // Quote a CSV field only when it contains a comma, quote or newline.
    private String csvField(String value) {
        if (value == null) {
            return "";
        }
        if (value.contains(",") || value.contains("\"") || value.contains("\n")) {
            return "\"" + value.replace("\"", "\"\"") + "\"";
        }
        return value;
    }

    // =========================================================================
    // Run enrollments
    // =========================================================================

    @GetMapping({"/courseruns/{id}/enrollments", "/courseruns/{id}/enrollments/"})
    public String runEnrollments(@PathVariable String slug,
                                 @PathVariable Long id,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
        }

        CourseRun run = courseRunRepository.findWithInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Course run not found"));

        boolean canInstruct = ctx.canInstruct();
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment enrollment : enrollments) {
            enrolledUserIds.add(enrollment.getUser().getId());
        }

        // Course participants not already in this run, for the enroll select.
        // Only offered to instructors and staff — everyone else sees the
        // roster read-only.
        List<CourseUser> candidates = new ArrayList<>();
        if (canInstruct) {
            for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
                if (!enrolledUserIds.contains(cu.getUser().getId())) {
                    candidates.add(cu);
                }
            }
        }

        // Move destinations per participant: the course's runs they are not
        // already enrolled in (across every run, not just this one) — never the
        // run they are being moved from, never a run they already hold. No
        // control is offered when there are no candidates left.
        Map<Long, List<CourseRun>> moveTargets = new HashMap<>();
        if (canInstruct) {
            Set<Long> moveUsersSeen = new HashSet<>();
            for (CourseRunEnrollment enrollment : enrollments) {
                User participant = enrollment.getUser();
                if (!moveUsersSeen.add(participant.getId())) continue;
                Set<Long> enrolledIn = new HashSet<>();
                for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByUserAndCourseId(participant, course.getId())) {
                    enrolledIn.add(e.getCourseRun().getId());
                }
                List<CourseRun> targets = new ArrayList<>();
                for (CourseRun other : courseRunRepository.findByCourseOrderByStartDate(course)) {
                    if (!enrolledIn.contains(other.getId())) {
                        targets.add(other);
                    }
                }
                if (!targets.isEmpty()) {
                    moveTargets.put(participant.getId(), targets);
                }
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("candidates", candidates);
        model.addAttribute("moveTargets", moveTargets);
        model.addAttribute("currentUser", user);
        return "courses/course_run_enrollments";
    }

    @PostMapping({"/courseruns/{id}/enrollments", "/courseruns/{id}/enrollments/"})
    public String enrollInRun(@PathVariable String slug,
                              @PathVariable Long id,
                              @RequestParam(name = "course_user_id", required = false) Long courseUserId,
                              @AuthenticationPrincipal UserDetails principal,
                              RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
        }
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", "Only instructors can change enrollments.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Course run not found"));

        CourseUser cu = courseUserRepository.findWithUserById(courseUserId)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Participant not found"));

        if (courseRunEnrollmentRepository.findByUserAndCourseRun(cu.getUser(), run).isPresent()) {
            redirectAttributes.addFlashAttribute("infoMessage", "Already enrolled in this run.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        long count = courseRunEnrollmentRepository.countByCourseRun(run);
        CourseRunEnrollment enrollment = new CourseRunEnrollment();
        enrollment.setUser(cu.getUser());
        enrollment.setCourseRun(run);
        enrollment.setSequence((int) count + 1);
        courseRunEnrollmentRepository.save(enrollment);

        redirectAttributes.addFlashAttribute("successMessage",
                "Enrolled " + cu.getUser().getUsername() + " in " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    @PostMapping({"/courseruns/{id}/enrollments/{enrollmentId}/remove",
                 "/courseruns/{id}/enrollments/{enrollmentId}/remove/"})
    public String removeFromRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @PathVariable Long enrollmentId,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
        }
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", "Only instructors can change enrollments.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Course run not found"));

        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findWithUserById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Enrollment not found"));

        courseRunEnrollmentRepository.delete(enrollment);

        redirectAttributes.addFlashAttribute("successMessage",
                "Removed " + enrollment.getUser().getUsername() + " from " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    // Move the participant to another run: their test results stay where they
    // were recorded (they belong to the run they were recorded in), so the
    // cross-run progress reads the same before and after the move.
    @PostMapping({"/courseruns/{id}/enrollments/{enrollmentId}/move",
                 "/courseruns/{id}/enrollments/{enrollmentId}/move/"})
    @Transactional
    public String moveToRun(@PathVariable String slug,
                            @PathVariable Long id,
                            @PathVariable Long enrollmentId,
                            @RequestParam(name = "target_run_id", required = false) Long targetRunId,
                            @AuthenticationPrincipal UserDetails principal,
                            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
        }
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", "Only instructors can change enrollments.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Course run not found"));

        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findWithUserById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Enrollment not found"));

        CourseRun target = courseRunRepository.findWithCourseById(targetRunId)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Course run not found"));

        User participant = enrollment.getUser();
        if (target.getId().equals(run.getId())
                || courseRunEnrollmentRepository.findByUserAndCourseRun(participant, target).isPresent()) {
            redirectAttributes.addFlashAttribute("infoMessage", "Already enrolled in that run.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        courseRunEnrollmentRepository.delete(enrollment);

        long count = courseRunEnrollmentRepository.countByCourseRun(target);
        CourseRunEnrollment moved = new CourseRunEnrollment();
        moved.setUser(participant);
        moved.setCourseRun(target);
        moved.setSequence((int) count + 1);
        courseRunEnrollmentRepository.save(moved);

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + participant.getUsername() + " to " + target.getTitle() + ".");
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

        List<Test> courseTests = testRepository.findByCourseOrderByRunningNumber(course);
        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);
        Map<Long, Long> defaultTestByParticipant = new HashMap<>();
        for (CourseUser cu : participants) {
            progressService.nextNotYetPassedTest(cu.getUser(), course)
                    .ifPresent(t -> defaultTestByParticipant.put(cu.getUser().getId(), t.getId()));
        }
        Map<Long, Long> defaultTestByRegistration = new HashMap<>();
        for (TestRegistration reg : registrations) {
            progressService.nextNotYetPassedTest(reg.getUser(), course)
                    .ifPresent(t -> defaultTestByRegistration.put(reg.getId(), t.getId()));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("currentUser", user);
        model.addAttribute("courseTests", courseTests);
        model.addAttribute("participants", participants);
        model.addAttribute("defaultTestByParticipant", defaultTestByParticipant);
        model.addAttribute("defaultTestByRegistration", defaultTestByRegistration);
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
        List<String> scoreErrors = new ArrayList<>();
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

            String scoreStr = params.get(prefix + "points");
            if (scoreStr != null && !scoreStr.isBlank()) {
                Double percentage = null;
                try {
                    percentage = Double.parseDouble(scoreStr.trim());
                } catch (NumberFormatException ignored) {}
                if (percentage == null || Double.isNaN(percentage) || Double.isInfinite(percentage)
                        || percentage < 0 || percentage > 100) {
                    scoreErrors.add(scoreStr.trim() + " is not a valid score for " + reg.getUser().getDisplayName() +
                            ": scores must be a percentage between 0 and 100. The score was not saved.");
                } else {
                    result.setPercentage(percentage);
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
            redirectAttributes.addFlashAttribute("errorMessage", String.join(" ", scoreErrors));
        } else {
            redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        }
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    // =========================================================================
    // Correct registrations on the record-results page
    //
    // Walk-ins and wrong-test corrections are plain record fixes: they may
    // happen on exam day and afterwards, are never gated by the registration
    // deadline, and never create or change a score or pass/fail value.
    // =========================================================================

    @PostMapping("/test-dates/{id}/results/add")
    public String addRegistration(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam String participant_id,
                                  @RequestParam(required = false) String test_id,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        String redirect = "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";

        User participantUser = userRepository.findById(Long.valueOf(participant_id.trim()))
                .orElse(null);
        if (participantUser == null) {
            redirectAttributes.addFlashAttribute("errorMessage", "Unknown participant.");
            return redirect;
        }

        Test target;
        if (test_id == null || test_id.isBlank()) {
            target = progressService.nextNotYetPassedTest(participantUser, course).orElse(null);
            if (target == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        participantUser.getDisplayName() + " has a passing result for every test of this course; " +
                        "choose a test explicitly to register them.");
                return redirect;
            }
        } else {
            target = resolveTargetTest(test_id, course);
            if (target == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "Unknown test — choose a test of this course to register " + participantUser.getDisplayName() + " for.");
                return redirect;
            }
        }

        if (testRegistrationRepository.findByUserAndTestAndTestDate(participantUser, target, testDate).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participantUser.getDisplayName() + " is already registered for " + target.getTitle() + " on this date.");
            return redirect;
        }

        TestRegistration registration = new TestRegistration();
        registration.setUser(participantUser);
        registration.setTest(target);
        registration.setTestDate(testDate);
        testRegistrationRepository.save(registration);

        redirectAttributes.addFlashAttribute("successMessage",
                "Registered " + participantUser.getDisplayName() + " for " + target.getTitle() + ".");
        return redirect;
    }

    @PostMapping("/test-dates/{id}/results/changetest")
    public String changeRegistrationTest(@PathVariable String slug,
                                         @PathVariable Long id,
                                         @RequestParam Long registration_id,
                                         @RequestParam(required = false) String test_id,
                                         @AuthenticationPrincipal UserDetails principal,
                                         RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        String redirect = "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";

        TestRegistration reg = testRegistrationRepository.findWithDetailsById(registration_id)
                .filter(r -> r.getTestDate().getId().equals(testDate.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User participantUser = reg.getUser();

        Test target;
        if (test_id == null || test_id.isBlank()) {
            target = progressService.nextNotYetPassedTest(participantUser, course).orElse(null);
            if (target == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        participantUser.getDisplayName() + " has a passing result for every test of this course; " +
                        "choose a test explicitly to move the registration to.");
                return redirect;
            }
        } else {
            target = resolveTargetTest(test_id, course);
            if (target == null) {
                redirectAttributes.addFlashAttribute("errorMessage", "Unknown test — choose a test of this course.");
                return redirect;
            }
        }

        if (target.getId().equals(reg.getTest().getId())) {
            redirectAttributes.addFlashAttribute("successMessage",
                    participantUser.getDisplayName() + " is already registered for " + target.getTitle() + " on this date.");
            return redirect;
        }

        if (testRegistrationRepository.findByUserAndTestAndTestDate(participantUser, target, testDate).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participantUser.getDisplayName() + " is already registered for " + target.getTitle() + " on this date.");
            return redirect;
        }

        Test previousTest = reg.getTest();
        reg.setTest(target);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + participantUser.getDisplayName() + " from " + previousTest.getTitle() +
                " to " + target.getTitle() + ".");
        return redirect;
    }

    private Test resolveTargetTest(String testId, Course course) {
        if (testId == null || testId.isBlank()) return null;
        return testRepository.findById(Long.valueOf(testId.trim()))
                .filter(t -> t.getCourse().getId().equals(course.getId()))
                .orElse(null);
    }
}
