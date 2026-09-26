package de.pacer.controller;

import org.springframework.stereotype.Controller;
import org.springframework.web.bind.annotation.*;

/**
 * Alias routes: the same run-management pages are also reachable without the
 * {@code /instructor} segment (e.g. {@code /courses/{slug}/courseruns/...}).
 * They simply redirect to the canonical instructor-area routes, so behaviour
 * lives in one place.
 */
@Controller
@RequestMapping("/courses/{slug}/courseruns")
public class CourseRunAliasController {

    @GetMapping
    public String list(@PathVariable String slug,
                       @RequestParam(name = "status", required = false) String status,
                       @RequestParam(name = "scope", required = false) String scope) {
        StringBuilder url = new StringBuilder("/courses/").append(slug).append("/instructor/courseruns");
        StringBuilder query = new StringBuilder();
        if (status != null && !status.isBlank()) {
            query.append("status=").append(status);
        }
        if (scope != null && !scope.isBlank()) {
            if (query.length() > 0) query.append("&");
            query.append("scope=").append(scope);
        }
        if (query.length() > 0) {
            url.append("?").append(query);
        }
        return "redirect:" + url;
    }

    @GetMapping("/new")
    public String create(@PathVariable String slug) {
        return "redirect:/courses/" + slug + "/instructor/courseruns/new";
    }

    @GetMapping("/{id}/edit")
    public String edit(@PathVariable String slug, @PathVariable Long id) {
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit";
    }

    @GetMapping("/{id}/testdates")
    public String testDates(@PathVariable String slug, @PathVariable Long id) {
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/testdates";
    }

    @GetMapping("/{id}/schedule")
    public String schedule(@PathVariable String slug, @PathVariable Long id) {
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/schedule";
    }
}
