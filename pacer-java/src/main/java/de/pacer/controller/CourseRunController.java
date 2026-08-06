package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.repository.*;
import de.pacer.web.CourseContext;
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

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.util.*;
import java.util.stream.Collectors;

@Controller
@RequestMapping("/courses/{slug}/instructor/courseruns")
public class CourseRunController {

    private final CourseRepository courseRepository;
    private final CourseUserRepository courseUserRepository;
    private final CourseRunRepository courseRunRepository;
    private final CourseRunEnrollmentRepository courseRunEnrollmentRepository;
    private final TestDateRepository testDateRepository;
    private final UserRepository userRepository;

    public CourseRunController(CourseRepository courseRepository,
                               CourseUserRepository courseUserRepository,
                               CourseRunRepository courseRunRepository,
                               CourseRunEnrollmentRepository courseRunEnrollmentRepository,
                               TestDateRepository testDateRepository,
                               UserRepository userRepository) {
        this.courseRepository = courseRepository;
        this.courseUserRepository = courseUserRepository;
        this.courseRunRepository = courseRunRepository;
        this.courseRunEnrollmentRepository = courseRunEnrollmentRepository;
        this.testDateRepository = testDateRepository;
        this.userRepository = userRepository;
    }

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

    @GetMapping("")
    public String list(@PathVariable String slug,
                       @RequestParam(required = false) String statusFilter,
                       @RequestParam(required = false) String scope,
                       @AuthenticationPrincipal UserDetails principal,
                       Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs = courseRunRepository.findByCourse(course);

        // Filter by status
        if (statusFilter != null && !statusFilter.equals("all")) {
            runs = runs.stream().filter(r -> r.getStatus().equals(statusFilter)).collect(Collectors.toList());
        }

        // Filter by scope (my runs / all runs)
        if ("my".equals(scope)) {
            runs = runs.stream().filter(r -> r.getInstructor() != null && r.getInstructor().getId().equals(user.getId())).collect(Collectors.toList());
        }

        // Sort order: semester descending, then study program ascending, then course level ascending. 
        // Semester unset (null) sorts last.
        runs.sort((a, b) -> {
            if (a.getSemester() == null && b.getSemester() == null) return 0;
            if (a.getSemester() == null) return 1;
            if (b.getSemester() == null) return -1;
            int cmp = b.getSemester().compareTo(a.getSemester());
            if (cmp != 0) return cmp;

            String spA = a.getStudyProgram();
            String spB = b.getStudyProgram();
            if (spA == null && spB == null) return 0;
            if (spA == null) return 1;
            if (spB == null) return -1;
            int cmpSp = spA.compareTo(spB);
            if (cmpSp != 0) return cmpSp;

            String clA = a.getCourseLevel();
            String clB = b.getCourseLevel();
            if (clA == null && clB == null) return 0;
            if (clA == null) return 1;
            if (clB == null) return -1;
            return clA.compareTo(clB);
        });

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
        model.addAttribute("statusFilter", statusFilter);
        model.addAttribute("scope", scope);
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    @GetMapping("/new")
    public String createForm(@PathVariable String slug,
                             @AuthenticationPrincipal UserDetails principal,
                             Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        model.addAttribute("course", course);
        model.addAttribute("run", new CourseRun());
        model.addAttribute("instructors", getInstructorCandidates(course));
        model.addAttribute("ctx", ctx);
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/new")
    public String create(@PathVariable String slug,
                         @RequestParam Map<String, String> params,
                         @AuthenticationPrincipal UserDetails principal,
                         RedirectAttributes ra) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        String status = params.get("status");
        String semester = params.get("semester");

        if (!"demo".equals(status)) {
            if (semester == null || !semester.matches("^\\d{4}-(SS|WS)$")) {
                ra.addFlashAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
                return "redirect:/courses/" + slug + "/instructor/courseruns/new";
            }
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(params.get("title"));
        run.setStatus(status != null ? status : "active");
        run.setSemester(semester);
        run.setStudyProgram(params.get("study_program"));
        run.setCourseLevel(params.get("course_level"));
        
        String instructorEmail = params.get("instructor");
        if (instructorEmail != null) {
            userRepository.findByEmail(instructorEmail).ifPresent(run::setInstructor);
        }

        run.setStartDate(LocalDate.parse(params.get("start_date")));
        run.setEndDate(LocalDate.parse(params.get("end_date")));
        run.setWeeks(Integer.parseInt(params.getOrDefault("weeks", "12")));
        run.setExcludedWeeks(params.getOrDefault("excluded_weeks", "[]"));
        run.setTestDateCount(Integer.parseInt(params.getOrDefault("test_date_count", "6")));

        courseRunRepository.save(run);
        ra.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    @PostMapping("/{id}/create-test-dates")
    @Transactional
    public String createTestDates(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam String first_date,
                                  @RequestParam String first_time,
                                  @RequestParam(name = "interval", defaultValue = "2") int intervalWeeks,
                                  @RequestParam(name = "number_of_tests", required = false) Integer numberOfTests,
                                  @RequestParam(required = false) String skipDates,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes ra) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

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

        testDateRepository.deleteByCourseRun(run);

        int generated = 0;
        LocalDate current = date;
        while (generated < count) {
            if (!skipSet.contains(current)) {
                TestDate td = new TestDate();
                td.setCourseRun(run);
                td.setScheduledAt(LocalDateTime.of(current, time));
                td.setRegistrationDeadline(LocalDateTime.of(current.minusDays(1), LocalTime.of(23, 59, 59)));
                testDateRepository.save(td);
                generated++;
            }
            current = current.plusWeeks(intervalWeeks);
        }

        ra.addFlashAttribute("successMessage", "Created " + generated + " test dates.");
        return "redirect:/courses/" + slug + "/courseruns/" + id + "/testdates";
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

        CourseRun run = courseRunRepository.findById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructors", getInstructorCandidates(course));
        model.addAttribute("ctx", ctx);
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/{id}/edit")
    public String edit(@PathVariable String slug,
                       @PathVariable Long id,
                       @RequestParam Map<String, String> params,
                       @AuthenticationPrincipal UserDetails principal,
                       RedirectAttributes ra) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        String status = params.get("status");
        String semester = params.get("semester");

        if (!"demo".equals(status)) {
            if (semester == null || !semester.matches("^\\d{4}-(SS|WS)$")) {
                ra.addFlashAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
                return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit";
            }
        }

        run.setTitle(params.get("title"));
        run.setStatus(status != null ? status : "active");
        run.setSemester(semester);
        run.setStudyProgram(params.get("study_program"));
        run.setCourseLevel(params.get("course_level"));

        String instructorEmail = params.get("instructor");
        if (instructorEmail != null) {
            userRepository.findByEmail(instructorEmail).ifPresent(run::setInstructor);
        }

        run.setStartDate(LocalDate.parse(params.get("start_date")));
        run.setEndDate(LocalDate.parse(params.get("end_date")));
        run.setWeeks(Integer.parseInt(params.getOrDefault("weeks", "12")));
        run.setExcludedWeeks(params.getOrDefault("excluded_weeks", "[]"));
        run.setTestDateCount(Integer.parseInt(params.getOrDefault("test_date_count", "6")));

        courseRunRepository.save(run);
        ra.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    private List<User> getInstructorCandidates(Course course) {
        Set<User> candidates = new HashSet<>();
        candidates.addAll(userRepository.findAll().stream().filter(User::isStaff).collect(Collectors.toList()));
        candidates.addAll(courseUserRepository.findByCourse(course).stream()
                .filter(CourseUser::isInstructor)
                .map(CourseUser::getUser)
                .collect(Collectors.toList()));
        return new ArrayList<>(candidates);
    }
}
