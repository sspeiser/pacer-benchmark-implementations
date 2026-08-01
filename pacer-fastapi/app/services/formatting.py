from __future__ import annotations


def format_percentage(value: float | None) -> str:
    """Format a 0-100 test-result percentage for display.

    Whole percentages keep a single decimal place (``75.0``) so a converted
    score is unambiguous; fractions are shown to two decimal places with
    trailing zeros stripped (``71.666...`` -> ``71.67``). ``None`` (not yet
    graded) renders as an empty string.
    """
    if value is None:
        return ""
    s = f"{value:.2f}".rstrip("0").rstrip(".")
    if "." not in s:
        s += ".0"
    return s
