package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.repository.*;
import de.pacer.service.CourseRunService;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.mvc.support.RedirectAttributes;

import org.springframework.transaction.annotation.Transactional;
import java.io.PrintWriter;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.time.format.DateTimeFormatter;
import java.util.*;

@Controller
@RequestMapping("/courses/{slug}/instructor/courseruns")
public class CourseRunController {

    private final CourseRunService courseRunService;
    private final CourseRepository courseRepository;
    private final UserRepository userRepository;
    private final CourseRunRepository courseRunRepository;
    private final TestDateRepository testDateRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
    private final de.pacer.repository.UnitRepository unitRepository;
    private final CourseRunEnrollmentRepository enrollmentRepository;

    public CourseRunController(CourseRunService courseRunService,
                               CourseRepository courseRepository,
                               UserRepository userRepository,
                               CourseRunRepository courseRunRepository,
                               TestDateRepository testDateRepository,
                               TestRegistrationRepository testRegistrationRepository,
                               TestResultRepository testResultRepository,
                               de.pacer.repository.UnitRepository unitRepository,
                               CourseRunEnrollmentRepository enrollmentRepository) {
        this.courseRunService = courseRunService;
        this.courseRepository = courseRepository;
        this.userRepository = userRepository;
        this.courseRunRepository = courseRunRepository;
        this.testDateRepository = testDateRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.testResultRepository = testResultRepository;
        this.unitRepository = unitRepository;
        this.enrollmentRepository = enrollmentRepository;
    }

    private User resolveUser(UserDetails principal) {
        return userRepository.findByEmail(principal.getUsername())
                .orElseThrow(() -> new IllegalStateException("User not found"));
    }

    private Course resolveCourse(String slug) {
        return courseRepository.findBySlug(slug)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Course not found"));
    }

    @GetMapping("")
    public String listRuns(@PathVariable String slug,
                           @RequestParam(required = false) String status,
                           @RequestParam(required = false, defaultValue = "all-runs") String scope,
                           @AuthenticationPrincipal UserDetails principal,
                           Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        List<CourseRun> runs = courseRunService.findRunsForCourse(slug, status, scope, user.getEmail());

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunService.countEnrolled(run));
            testDateCounts.put(run.getId(), courseRunService.countTestDates(run));
        }

        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("statusFilter", status == null ? "all" : status);
        model.addAttribute("scopeFilter", scope);
        model.addAttribute("currentUser", user);
        return "courses/courserun_list";
    }

    @GetMapping("/new")
    public String createForm(@PathVariable String slug,
                             @AuthenticationPrincipal UserDetails principal,
                             Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        model.addAttribute("course", course);
        model.addAttribute("run", new CourseRun());
        model.addAttribute("instructors", courseRunService.getInstructorCandidates(slug));
        model.addAttribute("currentUser", user);
        return "courses/courserun_form";
    }

    @PostMapping("/new")
    public String create(@PathVariable String slug,
                         @RequestParam String title,
                         @RequestParam(required = false) String semester,
                         @RequestParam(required = false) String study_program,
                         @RequestParam(required = false) String course_level,
                         @RequestParam Long instructor,
                         @RequestParam String status,
                         @RequestParam String start_date,
                         @RequestParam String end_date,
                         @RequestParam int weeks,
                         @RequestParam(required = false) String excluded_weeks,
                         @RequestParam int test_date_count,
                         @AuthenticationPrincipal UserDetails principal,
                         RedirectAttributes ra) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        // Validation for semester format if not Demo
        if (!"demo".equalsIgnoreCase(status)) {
            if (semester == null || !semester.matches("^\\d{4}-(SS|WS)$")) {
                ra.addFlashAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
                return "redirect:/courses/" + slug + "/instructor/courseruns/new";
            }
        }

        User instructorUser = userRepository.findById(Long.valueOf(instructor))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRun run = new CourseRun();
        run.setTitle(title);
        run.setSemester(semester);
        run.setStudyProgram(study_program);
        run.setCourseLevel(course_level);
        run.setInstructor(instructorUser);
        run.setStatus(status);
        run.setStartDate(LocalDate.parse(start_date));
        run.setEndDate(LocalDate.parse(end_date));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excluded_weeks == null ? "[]" : excluded_weeks);
        run.setTestDateCount(test_date_count);

        courseRunService.createRun(slug, run);
        ra.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    @GetMapping("/{id}/edit")
    public String editForm(@PathVariable String slug,
                           @PathVariable Long id,
                           @AuthenticationPrincipal UserDetails principal,
                           Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructors", courseRunService.getInstructorCandidates(slug));
        model.addAttribute("currentUser", user);
        return "courses/courserun_form";
    }

    @PostMapping("/{id}/edit")
    public String update(@PathVariable String slug,
                         @PathVariable Long id,
                         @RequestParam String title,
                         @RequestParam(required = false) String semester,
                         @RequestParam(required = false) String study_program,
                         @RequestParam(required = false) String course_level,
                         @RequestParam Long instructor,
                         @RequestParam String status,
                         @RequestParam String start_date,
                         @RequestParam String end_date,
                         @RequestParam int weeks,
                         @RequestParam(required = false) String excluded_weeks,
                         @RequestParam int test_date_count,
                         @AuthenticationPrincipal UserDetails principal,
                         RedirectAttributes ra) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        // Validation for semester format if not Demo
        if (!"demo".equalsIgnoreCase(status)) {
            if (semester == null || !semester.matches("^\\d{4}-(SS|WS)$")) {
                ra.addFlashAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
                return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit";
            }
        }

        User instructorUser = userRepository.findById(Long.valueOf(instructor))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRun updates = new CourseRun();
        updates.setTitle(title);
        updates.setSemester(semester);
        updates.setStudyProgram(study_program);
        updates.setCourseLevel(course_level);
        updates.setInstructor(instructorUser);
        updates.setStatus(status);
        updates.setStartDate(LocalDate.parse(start_date));
        updates.setEndDate(LocalDate.parse(end_date));
        updates.setWeeks(weeks);
        updates.setExcludedWeeks(excluded_weeks == null ? "[]" : excluded_weeks);
        updates.setTestDateCount(test_date_count);

        courseRunService.updateRun(id, updates);
        ra.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    @GetMapping("/{id}/schedule")
    public String schedule(@PathVariable String slug,
                           @PathVariable Long id,
                           @AuthenticationPrincipal UserDetails principal,
                           Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        List<CourseRunEnrollment> enrollments = enrollmentRepository.findByCourseRun(run);

        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("units", units);
        model.addAttribute("testDates", testDates);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("currentUser", user);
        return "courses/course_run_schedule";
    }

    @GetMapping("/{id}/create-test-dates")
    public String createTestDatesForm(@PathVariable String slug,
                                      @PathVariable Long id,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("currentUser", user);
        return "courses/create_test_dates";
    }

    @PostMapping("/{id}/create-test-dates")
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

        LocalDate date = LocalDate.parse(firstDate);
        LocalTime time = LocalTime.parse(firstTime);
        int count = (numberOfTests != null && numberOfTests > 0) ? numberOfTests : run.getTestDateCount();

        testDateRepository.deleteByCourseRun(run);

        List<TestDate> created = new ArrayList<>();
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

        redirectAttributes.addFlashAttribute("successMessage", "Created " + generated + " test dates.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/schedule";
    }

    @GetMapping("/{id}/testdates")
    public String testDates(@PathVariable String slug,
                            @PathVariable Long id,
                            @AuthenticationPrincipal UserDetails principal,
                            Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);

        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("testDates", testDates);
        model.addAttribute("currentUser", user);
        return "courses/course_run_testdates";
    }

    @GetMapping("/{id}/testdates/results")
    public String resultsForm(@PathVariable String slug,
                              @PathVariable Long id,
                              @RequestParam Long dateId,
                              @AuthenticationPrincipal UserDetails principal,
                              Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        TestDate testDate = testDateRepository.findWithCourseRunById(dateId)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);
        Map<Long, TestResult> resultByRegistrationId = new HashMap<>();
        for (TestRegistration reg : registrations) {
            testResultRepository.findByTestRegistration(reg).ifPresent(r -> resultByRegistrationId.put(reg.getId(), r));
        }

        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    @PostMapping("/{id}/testdates/results")
    public String recordTestResults(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @RequestParam Long dateId,
                                    @RequestParam Map<String, String> params,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        TestDate testDate = testDateRepository.findWithCourseRunById(dateId)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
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
            if (percentageStr != null && !percentageStr.isBlank()) {
                try {
                    double val = Double.parseDouble(percentageStr.trim());
                    if (val < 0 || val > 100) {
                        redirectAttributes.addFlashAttribute("errorMessage", "Score for " + reg.getUser().getDisplayName() + " must be between 0 and 100.");
                    } else {
                        result.setPercentage(val);
                    }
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
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/testdates";
    }

    @GetMapping("/{id}/testdates/export")
    public void exportTestDate(@PathVariable String slug,
                               @PathVariable Long id,
                               @RequestParam Long dateId,
                               @AuthenticationPrincipal UserDetails principal,
                               HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        TestDate testDate = testDateRepository.findWithCourseRunById(dateId)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        response.setContentType("text/csv");
        String filename = "testdate_" + dateId + "_registrations.csv";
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
}
