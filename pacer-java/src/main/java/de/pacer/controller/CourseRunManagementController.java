package de.pacer.controller;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseRunEnrollment;
import de.pacer.domain.CourseUser;
import de.pacer.domain.TestDate;
import de.pacer.domain.User;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunEnrollmentRepository;
import de.pacer.repository.CourseRunRepository;
import de.pacer.repository.CourseUserRepository;
import de.pacer.repository.TestDateRepository;
import de.pacer.repository.TestRegistrationRepository;
import de.pacer.repository.UserRepository;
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
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * Instructor-facing management of course runs: the course-run list with status
 * and scope filters, the create/edit forms, and the per-run test-dates page.
 */
@Controller
@RequestMapping("/courses/{slug}/instructor/courseruns")
public class CourseRunManagementController {

    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");
    private static final String SEMESTER_MESSAGE = "Semester must look like 2026-WS or 2026-SS.";

    private final CourseRepository courseRepository;
    private final CourseUserRepository courseUserRepository;
    private final CourseRunRepository courseRunRepository;
    private final CourseRunEnrollmentRepository courseRunEnrollmentRepository;
    private final TestDateRepository testDateRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final UserRepository userRepository;
    private final ObjectMapper objectMapper;
    private final ProgressService progressService;

    public CourseRunManagementController(CourseRepository courseRepository,
                                         CourseUserRepository courseUserRepository,
                                         CourseRunRepository courseRunRepository,
                                         CourseRunEnrollmentRepository courseRunEnrollmentRepository,
                                         TestDateRepository testDateRepository,
                                         TestRegistrationRepository testRegistrationRepository,
                                         UserRepository userRepository,
                                         ObjectMapper objectMapper,
                                         ProgressService progressService) {
        this.courseRepository = courseRepository;
        this.courseUserRepository = courseUserRepository;
        this.courseRunRepository = courseRunRepository;
        this.courseRunEnrollmentRepository = courseRunEnrollmentRepository;
        this.testDateRepository = testDateRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.userRepository = userRepository;
        this.objectMapper = objectMapper;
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

    private CourseRun resolveRun(Long id, Course course) {
        return courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Course run not found"));
    }

    /**
     * Candidates for the assigned-instructor select: every staff user of the
     * application together with every instructor of the course, plus (if set)
     * the run's currently assigned instructor, deduplicated and sorted by
     * username.
     */
    private List<User> instructorCandidates(Course course, CourseRun run) {
        Map<Long, User> byId = new LinkedHashMap<>();
        for (User u : userRepository.findByIsStaffTrue()) {
            byId.put(u.getId(), u);
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            byId.put(cu.getUser().getId(), cu.getUser());
        }
        if (run != null && run.getInstructor() != null) {
            byId.put(run.getInstructor().getId(), run.getInstructor());
        }
        return byId.values().stream()
                .sorted(Comparator.comparing(User::getUsername, Comparator.nullsLast(String::compareTo)))
                .toList();
    }

    private boolean semesterInvalid(String semester, String status) {
        if (semester == null || semester.isBlank()) return false;
        if ("demo".equals(status)) return false;
        return !SEMESTER_PATTERN.matcher(semester).matches();
    }

    private String excludedWeeksToJson(String raw) {
        if (raw == null || raw.isBlank()) return "[]";
        List<Integer> weeks = new ArrayList<>();
        for (String part : raw.split("[,\\s]+")) {
            String trimmed = part.trim();
            if (trimmed.isEmpty()) continue;
            try {
                weeks.add(Integer.parseInt(trimmed));
            } catch (NumberFormatException ignored) {
                // ignore unparseable entries
            }
        }
        try {
            return objectMapper.writeValueAsString(weeks);
        } catch (Exception e) {
            return "[]";
        }
    }

    private String jsonToExcludedWeeks(String json) {
        if (json == null || json.isBlank() || "[]".equals(json)) return "";
        try {
            List<Integer> list = objectMapper.readValue(json, new TypeReference<>() {});
            return list.stream().map(String::valueOf).reduce((a, b) -> a + ", " + b).orElse("");
        } catch (Exception e) {
            return "";
        }
    }

    // =========================================================================
    // Course-run list
    // =========================================================================

    @GetMapping("")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(required = false) String status,
                                 @RequestParam(required = false) String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs = courseRunRepository.findByCourseForList(course);
        if (status != null && !status.isBlank() && !"all".equals(status)) {
            runs = runs.stream().filter(r -> status.equals(r.getStatus())).toList();
        }
        if ("mine".equals(scope)) {
            runs = runs.stream().filter(r -> r.getInstructor() != null && r.getInstructor().getId().equals(user.getId())).toList();
        }

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Long> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            // Staff-role users never count toward a run's Enrolled total.
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRunExcludingStaff(run));
            testDateCounts.put(run.getId(), testDateRepository.countByCourseRun(run));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("statusParam", status == null ? "all" : status);
        model.addAttribute("scopeParam", scope == null ? "all" : scope);
        model.addAttribute("currentUser", user);
        return "courses/course_run_list";
    }

    // =========================================================================
    // Create / edit forms
    // =========================================================================

    @GetMapping("/new")
    public String createForm(@PathVariable String slug,
                             @AuthenticationPrincipal UserDetails principal,
                             Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setStatus("active");
        populateFormModel(model, ctx, course, run, user);
        return "courses/course_run_form";
    }

    @PostMapping("/new")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String study_program,
                                  @RequestParam(required = false) String course_level,
                                  @RequestParam(required = false) Long instructor,
                                  @RequestParam(required = false) String status,
                                  @RequestParam(required = false) String start_date,
                                  @RequestParam(required = false) String end_date,
                                  @RequestParam(required = false) Integer weeks,
                                  @RequestParam(required = false) String excluded_weeks,
                                  @RequestParam(required = false) Integer test_date_count,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes,
                                  Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        String effectiveStatus = (status == null || status.isBlank()) ? "active" : status.toLowerCase();

        CourseRun run = new CourseRun();
        run.setCourse(course);
        applyForm(run, title, semester, study_program, course_level, instructor, effectiveStatus,
                start_date, end_date, weeks, excluded_weeks, test_date_count);

        if (semesterInvalid(semester, effectiveStatus)) {
            model.addAttribute("errorMessage", SEMESTER_MESSAGE);
            populateFormModel(model, ctx, course, run, user);
            return "courses/course_run_form";
        }

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
    }

    @GetMapping("/{id}/edit")
    public String editForm(@PathVariable String slug,
                           @PathVariable Long id,
                           @AuthenticationPrincipal UserDetails principal,
                           Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = resolveRun(id, course);
        populateFormModel(model, ctx, course, run, user);
        return "courses/course_run_form";
    }

    @PostMapping("/{id}/edit")
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String study_program,
                                  @RequestParam(required = false) String course_level,
                                  @RequestParam(required = false) Long instructor,
                                  @RequestParam(required = false) String status,
                                  @RequestParam(required = false) String start_date,
                                  @RequestParam(required = false) String end_date,
                                  @RequestParam(required = false) Integer weeks,
                                  @RequestParam(required = false) String excluded_weeks,
                                  @RequestParam(required = false) Integer test_date_count,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes,
                                  Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = resolveRun(id, course);
        String effectiveStatus = (status == null || status.isBlank()) ? run.getStatus() : status.toLowerCase();

        applyForm(run, title, semester, study_program, course_level, instructor, effectiveStatus,
                start_date, end_date, weeks, excluded_weeks, test_date_count);

        if (semesterInvalid(semester, effectiveStatus)) {
            model.addAttribute("errorMessage", SEMESTER_MESSAGE);
            populateFormModel(model, ctx, course, run, user);
            return "courses/course_run_form";
        }

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
    }

    private void applyForm(CourseRun run, String title, String semester, String studyProgram,
                           String courseLevel, Long instructorId, String status,
                           String startDate, String endDate, Integer weeks,
                           String excludedWeeks, Integer testDateCount) {
        run.setTitle(title);
        run.setSemester(blankToNull(semester));
        run.setStudyProgram(blankToNull(studyProgram));
        run.setCourseLevel(blankToNull(courseLevel));
        run.setInstructor(instructorId == null ? null : userRepository.findById(instructorId).orElse(null));
        run.setStatus(status);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks != null ? weeks : 12);
        run.setExcludedWeeks(excludedWeeksToJson(excludedWeeks));
        run.setTestDateCount(testDateCount != null ? testDateCount : 6);
    }

    private String blankToNull(String value) {
        return (value == null || value.isBlank()) ? null : value.trim();
    }

    private void populateFormModel(Model model, CourseContext ctx, Course course, CourseRun run, User currentUser) {
        List<User> candidates = instructorCandidates(course, run);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructorCandidates", candidates);
        model.addAttribute("excludedWeeksText", jsonToExcludedWeeks(run.getExcludedWeeks()));
        model.addAttribute("currentUser", currentUser);
    }

    // =========================================================================
    // Per-run test dates page
    // =========================================================================

    @GetMapping("/{id}/testdates")
    public String testDates(@PathVariable String slug,
                            @PathVariable Long id,
                            @AuthenticationPrincipal UserDetails principal,
                            Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = resolveRun(id, course);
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
    // Per-run overview
    // =========================================================================

    @GetMapping("/{id}/overview")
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

        CourseRun run = resolveRun(id, course);
        List<CourseUser> participants = enrolledParticipants(run, course);
        List<ProgressService.ParticipantOverviewRow> rows = progressService.getInstructorOverview(course, participants);

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"course_run_" + id + "_overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed,Tests Failed,Course Runs,Next Unit,Next Test,Status");
            for (ProgressService.ParticipantOverviewRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%d,%d,%s,%s,%s%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed(), row.testsFailed(),
                        row.courseRuns(),
                        row.nextUnit() == null ? "" : row.nextUnit().getTitle(),
                        row.nextTest() == null ? "" : row.nextTest().getTitle(),
                        row.status().label());
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("rows", rows);
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
    }

    // =========================================================================
    // Per-run enrollments
    // =========================================================================

    @GetMapping("/{id}/enrollments")
    public String runEnrollments(@PathVariable String slug,
                                 @PathVariable Long id,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);

        // The enrollments page itself is viewable by anyone who reaches it; the
        // mutating controls are restricted to instructors (see the template and
        // the POST handlers below).
        CourseRun run = resolveRun(id, course);
        populateEnrollmentsModel(model, ctx, course, run);
        model.addAttribute("currentUser", user);
        if (!ctx.canInstruct()) {
            model.addAttribute("errorMessage", "Only instructors can change enrollments.");
        }
        return "courses/course_run_enrollments";
    }

    /**
     * Shared model for the per-run enrollments page. Rendered both for the GET
     * page and when a non-instructor attempt at enroll/move/remove is refused.
     */
    private void populateEnrollmentsModel(Model model, CourseContext ctx, Course course, CourseRun run) {
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUsers(run);

        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment e : enrollments) {
            enrolledUserIds.add(e.getUser().getId());
        }
        List<CourseUser> candidates = new ArrayList<>();
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
            if (!enrolledUserIds.contains(cu.getUser().getId())) {
                candidates.add(cu);
            }
        }

        // Move-to-another-run candidates per enrollment: every other run of the
        // course the participant is not already enrolled in. No move control is
        // offered when the participant already holds every other run.
        List<CourseRun> allRuns = courseRunRepository.findByCourseForList(course);
        Map<Long, List<CourseRun>> moveCandidates = new HashMap<>();
        for (CourseRunEnrollment e : enrollments) {
            Set<Long> heldRunIds = new HashSet<>();
            for (CourseRunEnrollment ue : courseRunEnrollmentRepository.findByUserAndCourseId(e.getUser(), course.getId())) {
                heldRunIds.add(ue.getCourseRun().getId());
            }
            List<CourseRun> candidatesForUser = allRuns.stream()
                    .filter(r -> !r.getId().equals(run.getId()))
                    .filter(r -> !heldRunIds.contains(r.getId()))
                    .toList();
            if (!candidatesForUser.isEmpty()) {
                moveCandidates.put(e.getId(), candidatesForUser);
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("candidates", candidates);
        model.addAttribute("moveCandidates", moveCandidates);
    }

    @PostMapping("/{id}/enroll")
    public String enrollParticipant(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @RequestParam(name = "course_user_id") Long courseUserId,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            return refuseEnrollmentChange(model, user, ctx, course, id);
        }

        CourseRun run = resolveRun(id, course);
        CourseUser cu = courseUserRepository.findWithUserById(courseUserId)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Course participant not found"));

        if (courseRunEnrollmentRepository.findByUserAndCourseRun(cu.getUser(), run).isPresent()) {
            redirectAttributes.addFlashAttribute("infoMessage", "Already enrolled.");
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

    @PostMapping("/{id}/enrollments/{enrollmentId}/remove")
    public String removeFromRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @PathVariable Long enrollmentId,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes,
                                Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            return refuseEnrollmentChange(model, user, ctx, course, id);
        }

        CourseRun run = resolveRun(id, course);
        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findWithUserById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Enrollment not found"));

        String username = enrollment.getUser().getUsername();
        courseRunEnrollmentRepository.delete(enrollment);

        redirectAttributes.addFlashAttribute("successMessage",
                "Removed " + username + " from " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    @PostMapping("/{id}/enrollments/{enrollmentId}/move")
    @Transactional
    public String moveParticipant(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @PathVariable Long enrollmentId,
                                  @RequestParam(name = "target_run_id") Long targetRunId,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes,
                                  Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            return refuseEnrollmentChange(model, user, ctx, course, id);
        }

        CourseRun sourceRun = resolveRun(id, course);
        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findWithUserById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(sourceRun.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Enrollment not found"));

        CourseRun targetRun = resolveRun(targetRunId, course);
        if (targetRun.getId().equals(sourceRun.getId())) {
            redirectAttributes.addFlashAttribute("errorMessage", "Cannot move to the same run.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(enrollment.getUser(), targetRun).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Already enrolled in " + targetRun.getTitle() + ".");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        String username = enrollment.getUser().getUsername();
        long count = courseRunEnrollmentRepository.countByCourseRun(targetRun);
        CourseRunEnrollment moved = new CourseRunEnrollment();
        moved.setUser(enrollment.getUser());
        moved.setCourseRun(targetRun);
        moved.setSequence((int) count + 1);
        courseRunEnrollmentRepository.save(moved);
        courseRunEnrollmentRepository.delete(enrollment);

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + username + " to " + targetRun.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    /**
     * Non-instructors may view the enrollments page but not change anything on
     * it. Renders the page (without controls) together with the reason, so a
     * refused attempt lands back on a page that explains itself.
     */
    private String refuseEnrollmentChange(Model model, User user, CourseContext ctx, Course course, Long runId) {
        CourseRun run = resolveRun(runId, course);
        populateEnrollmentsModel(model, ctx, course, run);
        model.addAttribute("currentUser", user);
        model.addAttribute("errorMessage", "Only instructors can change enrollments.");
        return "courses/course_run_enrollments";
    }

    /**
     * The run's enrolled users as CourseUser records for this course. Enrolled
     * users without a course_user row get a synthetic (non-persisted) record so
     * the overview can still render progress figures for them. Staff-role users
     * never appear on any overview, so they are excluded.
     */
    private List<CourseUser> enrolledParticipants(CourseRun run, Course course) {
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUsers(run);
        List<CourseUser> participants = new ArrayList<>();
        for (CourseRunEnrollment e : enrollments) {
            if (e.getUser().isStaff()) continue;
            // findByCourseRunWithUsers JOIN FETCHes e.user, so attach that initialized
            // entity to the CourseUser instead of leaving a lazy proxy behind.
            CourseUser cu = courseUserRepository.findByUserAndCourse(e.getUser(), course).orElse(null);
            if (cu == null) {
                cu = new CourseUser();
                cu.setCourse(course);
                cu.setPace("normal");
            }
            cu.setUser(e.getUser());
            participants.add(cu);
        }
        return participants;
    }
}
