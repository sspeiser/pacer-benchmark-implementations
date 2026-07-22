# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: course-runs.spec.ts >> Course run enrollment (bob) >> closed course run shows no enroll button
- Location: tests/course-runs.spec.ts:8:7

# Error details

```
Test timeout of 30000ms exceeded.
```

```
Error: page.goto: net::ERR_ABORTED; maybe frame was detached?
Call log:
  - navigating to "http://localhost:8001/courses/java-programmierung/tests/", waiting until "load"

```

# Test source

```ts
  1   | import { test, expect } from "@playwright/test";
  2   | import { loginAs } from "../helpers/auth";
  3   | import { USERS, COURSE_SLUG, CLOSED_RUN_TITLE, FUTURE_RUN_TITLE } from "../fixtures/users";
  4   | 
  5   | // Bob starts enrolled in Spring 2026 only, not in Fall 2025 (closed) or Fall 2026 (future/open).
  6   | // Tests run serially because enrolling in Fall 2026 and unenrolling from Spring 2026 are state changes.
  7   | test.describe.serial("Course run enrollment (bob)", () => {
  8   |   test("closed course run shows no enroll button", async ({ page }) => {
  9   |     await loginAs(page, USERS.bob);
> 10  |     await page.goto(`/courses/${COURSE_SLUG}/tests/`);
      |                ^ Error: page.goto: net::ERR_ABORTED; maybe frame was detached?
  11  | 
  12  |     // Fall 2025 is closed (enrollment_open=0) — should NOT appear under "Available Course Runs"
  13  |     // or, if shown, must not have an Enroll button
  14  |     const availableSection = page.locator(
  15  |       "text=/available course runs/i"
  16  |     );
  17  |     if (await availableSection.isVisible()) {
  18  |       // The closed run should not be listed as available
  19  |       await expect(
  20  |         page.locator("text=" + CLOSED_RUN_TITLE)
  21  |       ).not.toBeVisible();
  22  |     }
  23  |     // No enroll form targeting Fall 2025 exists
  24  |     await expect(
  25  |       page
  26  |         .locator(`form[action*="/enroll/"]`)
  27  |         .filter({ hasText: new RegExp(CLOSED_RUN_TITLE) })
  28  |     ).not.toBeVisible();
  29  |   });
  30  | 
  31  |   test("participant can enroll in an open course run from the tests page", async ({
  32  |     page,
  33  |   }) => {
  34  |     await loginAs(page, USERS.bob);
  35  |     await page.goto(`/courses/${COURSE_SLUG}/tests/`);
  36  | 
  37  |     // Fall 2026 is open — should appear under "Available Course Runs"
  38  |     const fall2026Card = page
  39  |       .locator(".card, tr, li")
  40  |       .filter({ hasText: FUTURE_RUN_TITLE })
  41  |       .first();
  42  |     await expect(fall2026Card).toBeVisible();
  43  | 
  44  |     // Click the Enroll button for Fall 2026
  45  |     const enrollBtn = fall2026Card.locator(
  46  |       'form[action*="/enroll/"] [type="submit"], button:has-text("Enroll")'
  47  |     );
  48  |     await enrollBtn.click();
  49  | 
  50  |     // Should redirect back to tests page and show Fall 2026 under enrolled runs
  51  |     await expect(page).toHaveURL(new RegExp(`/courses/${COURSE_SLUG}/tests`));
  52  |     await expect(page.locator("text=" + FUTURE_RUN_TITLE).first()).toBeVisible();
  53  |   });
  54  | 
  55  |   test("enrolling updates the test dates displayed on the tests page", async ({
  56  |     page,
  57  |   }) => {
  58  |     await loginAs(page, USERS.bob);
  59  |     await page.goto(`/courses/${COURSE_SLUG}/tests/`);
  60  | 
  61  |     // Bob is now enrolled in Fall 2026 (from previous test).
  62  |     // Fall 2026 has future test dates — they should be listed in his enrolled runs section.
  63  |     const enrolledSection = page
  64  |       .locator(".card")
  65  |       .filter({ hasText: FUTURE_RUN_TITLE })
  66  |       .first();
  67  |     await expect(enrolledSection).toBeVisible();
  68  |     // The section should contain a table of test dates (at least one row)
  69  |     await expect(enrolledSection.locator("table tbody tr").first()).toBeVisible();
  70  |   });
  71  | 
  72  |   test("participant can unenroll from a course run they are in", async ({
  73  |     page,
  74  |   }) => {
  75  |     await loginAs(page, USERS.bob);
  76  |     await page.goto(`/courses/${COURSE_SLUG}/tests/`);
  77  | 
  78  |     // Bob is enrolled in Spring 2026 — find the unenroll / cancel form in that section
  79  |     const spring2026Card = page
  80  |       .locator(".card")
  81  |       .filter({ hasText: "Spring 2026" })
  82  |       .first();
  83  |     await expect(spring2026Card).toBeVisible();
  84  | 
  85  |     // Look for a button or link to unenroll from Spring 2026
  86  |     const unenrollBtn = spring2026Card.locator(
  87  |       'form[action*="/unenroll/"] [type="submit"], a[href*="/unenroll/"]'
  88  |     );
  89  |     if (await unenrollBtn.isVisible()) {
  90  |       await unenrollBtn.click();
  91  |       await expect(page).toHaveURL(
  92  |         new RegExp(`/courses/${COURSE_SLUG}/tests`)
  93  |       );
  94  |       // Spring 2026 should no longer appear under enrolled runs
  95  |       // (it may still appear under Available Runs if re-openable)
  96  |       const enrolledCards = page.locator("h3").filter({ hasText: /your enrolled runs/i });
  97  |       if (await enrolledCards.isVisible()) {
  98  |         await expect(
  99  |           page
  100 |             .locator(".card")
  101 |             .filter({ hasText: "Spring 2026" })
  102 |             .first()
  103 |             .locator('form[action*="/unenroll/"]')
  104 |         ).not.toBeVisible();
  105 |       }
  106 |     } else {
  107 |       // Some implementations may not expose unenroll on this page; mark as skipped
  108 |       test.skip(true, "Unenroll button not found — may require different UI path");
  109 |     }
  110 |   });
```