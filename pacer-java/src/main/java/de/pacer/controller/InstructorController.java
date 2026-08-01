package de.pacer.controller;

import de.pacer.domain.*;
@Controller @RequestMapping("/courses/{slug}/instructor") public class InstructorController { ... }EOF && grep "GetMapping" src | wc -l || head --bytes=30 <src ; true 

    @GetMapping(value="/courseruns/{id}/overview")
    public String courseRunOverview(@PathVariable Long id, Model model) { return null; }
