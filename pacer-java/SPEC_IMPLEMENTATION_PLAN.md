# Implementation Plan for Instructor-scoped Navigation (Spec 2)

## Goals per spec:
R4/R1 - Menu shows direct entries to each Active run + Course Runs list, NO Overview entry removed  
R6/Part. scope - Run overview lists exactly that run's enrolled participants, not all course participants; each row has email visible + same figures as before now scoped to one run  
Back links from test-dates/schedule/enrollments pages back to the overview (not vice versa per spec)  
Course-run list View action opens run's overview  
R6/R11 Enroll relocating - relocated "existing enroll/remove capability" on /courseruns/{id}/enrollments/  
Run title always shown even when unset identity attrs  

## Required Changes

### 1. Repository: CourseRunRepository (already modified)
- Added `findByCourseRunWithOrder(runId)` query method to get run's current enrollees ordered by sequence/enrolledAt for display on enrollment pages and overview page rows
- Already has the JOIN FETCH user we need so each cre returned can show .getUser() directly

### 2. Controller: InstructorController - Add New Methods (BEFORE listCourseRuns at line ~301)

Insert after "Participants management" section ends (~line 293):

```java
// Course run overview (per-run, R6/R4 for menu entries and page content per spec R1-R7 etc.)
@GetMapping("/courseruns/{id}/overview")  
public String courseRunOverview(...) { ... returns courses/course_run_overview.html }

Schedule already exists at /courseruns/{id}/schedule/ - just reuse that, add "Back to course run" link template change needed. Same for test-dates and enrollments pages.
```

### 3. Templates Needed: 
- `courses/course_run_overview.html` - New page showing title header (+ instructor/status from run itself), schedule/testdate/enrollment links above participant table, per-spec R6 layout  
Modify existing to include "Back to course run" link in test-dates/schedule pages

### 4. Template modifications:
- `base.html`: Remove the static "Overview" menu entry (line ~62) that points directly at /overview - instead have each Active run title be its own clickable nav entry pointing to `/courseruns/{id}/overview/`  
OR better per spec R1-R3: keep current navigation structure but modify what's rendered? Let me re-read... The sidebar has 5 entries, one of which currently is "Overview" at /instructor/overview (the course-wide) - this gets REMOVED. Instead runs get their own menu entry labeled with title pointing to run overview path per R1-R3 spec requirement.

But wait! Looking back more carefully: the sidebar shows 5 entries for instructor section + an Overview link as one of them. Per spec, remove that static "Overview" (the course-wide participant table view) but keep all other navigation intact - just add separate menu entry to EACH Active run pointing at its /instructor/courseruns/{id}/overview/ page with label = the run's title per R1-R3:

Current instructor nav has 5 links. Per spec, remove "Overview" (the one that was course-wide) and replace it dynamically so each active run gets a clickable menu item instead... Actually re-reading carefully - the OLD "Overview" entry pointed at `/courses/{slug}/instructor/overview(slug=${course.slug})` which is the generic course participant overview. That's what needs removed per spec: "The previous Overview entry is removed."

Now for Active run entries in nav, I think we dynamically add them via `th:block if="${activeRun != null}"` or something - but Thymeleaf doesn't generate new links from a model like that automatically; instead we iterate runs and render link per each. Current layout:
```html
<nav>  
  <a href="/instructor/">Dashboard</a>
  <!-- OLD "Overview" line ~62 points at course overview -->
  <a href="/overview()">Overview</a> 
  ... other links including existing "Course runs", etc... wait the sidebar already has this:
  
Actually looking more carefully at base.html I see current instructor nav entries (after `canInstruct()` check):
- Dashboard /courses/{slug}/instructor/
- Overview /courses/{slug}/instructor/overview(slug=${course.slug}) <-- THIS is removed per spec R1-R3 
  - Wait no that's still the course participant overview at `/overview` not a run overview. Let me trace through...

Actually re-checking my earlier read of base.html:
Lines ~56-70 show instructor nav block which has entries like "Dashboard", then there WAS an old Overview link, and others including Participants/Access requests etc + "Course Runs" static entry at /courseruns. Per spec R1-R3 we need to replace that generic course-wide overview with one per run for each active one... Actually no wait - reading more carefully:

Per UI section in spec under Navigation bullet 2, the menu should show a direct entry labeled with *run's title* pointing at its own /instructor/courseruns/{id}/overview/ page. So instead of showing "Overview" as generic course participant table (old behavior), we now show each Active run by title which points to that specific run overview path - these are the new per-run entries for navigation purposes only, not a separate menu structure or anything complex beyond having multiple nav links dynamically rendered from one place? But Thymeleaf's template rendering doesn't loop and render different UI items based on model without explicit iteration in HTML...

OK let me look at what needs to change: currently base.html has these instructor section entries (lines ~56-70):
```html  
<div th:if="${ctx != null and ctx.canInstruct()}">
  <h4>Instructor</h4> 
  <nav>
    <!-- Dashboard link -->
    <!-- OVERVIEW LINK that gets removed per spec R1-R3 (line ~62 currently) -->    
    <!-- Access Requests, Participants links still kept there -->  
  </nav>
</div>
```

Per the UI section: menu should have entries in order as numbered list items. Item #5 is "Course Runs" pointing to /courseruns/. The new per-run title links would go between item 1 Dashboard and Course Runs - they're labeled with run titles (e.g., "Spring 2026"), not generic labels like "Run overview".

Implementation: modify base.html's instructor nav block to iterate over active runs for this user, render each as a link entry. Need model attribute `activeRuns` containing list of Active course runs where current logged-in user is the assigned Instructor (from earlier helper method). Then template iterates and shows them all between Dashboard and Course Runs navigation items:

```html
<div th:if="${ctx != null && ctx.canInstruct()}">  
  <h4>Instructor</h4> 
  <nav>
    <a href="@{/courses/{slug}/instructor(slug=${course.slug})}" ... >Dashboard</a>
    
    <!-- New dynamic per-run links, insert between Dashboard and Course Runs -->
    <div th:each="run : ${activeRuns}" class="th:block">  <!-- or use proper block/fragment handling? -->
      <li><a href="@{/courses/{slug}/instructor/courseruns/{id}(slug=${course.slug}, id=${run.id})}" ...>... run title</a></li>
    </div>
    
    <a href="..." >Course Runs...</a>  
  </nav>
</div> 
```

Actually wait - Thymeleaf doesn't render new UI items via loop iteration in a `<ul>` without proper list markers. I should change the instructor nav from being just inline links to maybe use an ordered or unordered HTML structure where each run gets a menu entry rendered inside same nav element's ul/li? Actually looking at template it might be simpler - keep all entries as separate div/span lines (or even th:inline="text" render text only) without needing proper list markers, Thymeleaf will just render plain `<a>` tags in order. But better would use consistent structure...

Let me try keeping the same style but inserting run title links: current instructor nav has each item as separate line with its link - I'll keep that approach and iterate runs between Dashboard entry ("line ~61" currently) and "Course Runs" entry (line 68). Actually re-checking earlier read of base.html lines showed `<a ...>` elements on consecutive lines without explicit list markup. So the simplest fix is: remove Overview link line, insert new run entries using th:block or iteration before Course Runs entry, label them with `run.title`.

For now let me implement by removing Overview entry and adding dynamic ones - I'll need to update base.html template first then add controller method that provides model attribute list. Let's start implementing:
```
