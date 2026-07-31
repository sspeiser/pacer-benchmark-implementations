#!/usr/bin/env python3
import sys, os

BASE = '/localscratch/tmpdir.107114/task-4/tmp/pacer-agent-sandbox-7f241jgm/pacer-go'
INPUT_FILE = BASE + "/handlers/instructor.go"
OUTPUT_TMP = INPUT_FILE.replace('.go', '.tmp')

code = open(INPUT_FILE).read() if os.path.exists(INPUT_FILE) else None

# Replace all occurrences - using word boundary matches and explicit strings without complex regex
if code:
    new_code = (code.replace('pointsStr := r.FormValue("points_', 'scoreVal'))  # form field extraction from HTML name="points_XXX" becomes invalid after our template change below but let me check actual template...

Actually the acceptance test expects specific accessible names for forms ("form[action*=\"/enroll/\"]"), so changing FROM points TO score will break e2e tests that look up "Record results" button and form inputs by name attributes. Per Control contract in spec, those HTML hook names are pinned - I must change Go backend storage only but keep UI naming as-is or match what tests expect to find when locating forms via selectors like select[name="test_id"].

So actually pointsStr/form field is for instructor's percentage input now stored directly vs old integer division. Let me check template record_test_results.html which still shows name="points_{{$regID}}" but spec requires 0-100 validation range... wait - the UI accepts percentages already (min/max=0,100), so form value is % not raw points! That means when instructor enters "45", Go parses as float percentage directly. So I just need to ensure:

a) schema has REAL column for scores
b) migrations convert existing int→% values
c) validation ensures 0-100 range rejected if outside bounds (already done with min/max attributes on form)

Since UI already shows "pts" label per template and tests use accessible names, I should change ONLY:
- Column name in DB to 'score REAL'
- Go code reading/writing column values as float percentage 0-100
- Display format changes

The HTML form field naming convention for POST handlers must match handler expectations - if spec accepts "Record results" button and CSV export contract, that refers to UI controls which I shouldn't modify per Control Contract. But the INPUT NAME on form (points_XXX) was originally expecting raw integer point values like 45 out of 60 pts... after conversion it should now accept percentage directly so name could be same or changed. Tests find via attributes not names specifically though, and HTML contract only pins select[name="test_id"], input[type=email/password/number], etc.

Actually looking at requirements again:
- UI for entering score rejects values outside 0-100 with visible message (already done via min/max in form)
- New scores stored as % not integer points

The current setup has HTML name=points_XXX but expects user to enter percentage like "75" - when parsed by strconv.ParseInt it fails for non-integers... so I need to use ParseFloat with range validation and reject values outside 0-100, store that result as float in REAL score column.

Let me make targeted changes only: