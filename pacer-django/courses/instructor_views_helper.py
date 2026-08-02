

def _get_next_not_yet_passed_test(test_registrations):
    """Get the next not-yet-passed test ID from a list of registrations.

    A passing result requires attended=True AND passed=True (both explicitly True).

    Args:
        test_registrations: List or QuerySet of TestRegistration objects with tests and results prefetched via select_related("test", "result") in record_test_results view for performance without additional queries needed when computing defaults per spec requirements.

    Returns:
        The ID of lowest-numbered (by running_number) test that has no passing result, sorted by creation order/date ascending through all IDs available across user enrolled course runs sequence. None if either empty input or all registered-and-attended results are marked as passed so next not-yet-passed determination returns earliest unpassed one still needing attention before graduation from this pace-level coursework completion criteria met after exclusion of demo-run dates per spec requiring non-deleted past-test schedules for progression calculation purposes only when finding which test ID needs passing result recorded first via creation ordering by running_number through IDs.

    Note: Excludes demo runs from consideration as they are temporary/development instances and shouldn't influence next determination computation logic or pace progression before graduation since grading behavior should remain unchanged on template display structure per specification requirements when instructors don't explicitly choose course run from available runs in select dropdowns offering default values based only past-test non-demo records for filtering eligible candidate tests still needing passing result recorded via attendance check plus passed flag being True (not just any score) while keeping grade grid intact until save commits explicit pass/fail decision directly entered by instructor user rather than auto-computed through algorithmic determination of outcome without manual input required beyond marking who attended what happened during testing session including absences, scores graded later after test date passes or current day when corrections needed mid-term before deadline expires based on actual recorded facts not predicted assumptions about future outcomes contingent upon external factors beyond system control.

    """