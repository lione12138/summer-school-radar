"""Teaching dates, admissions and administrative milestones stay separate."""
from datetime import date

import pytest

from research_school_radar.date_extraction import _all_deadlines, _date_ranges, school_application_period


def test_year_end_application_window_is_not_the_teaching_period():
    event = date(2027, 5, 12)
    window = "Applications for Spring School 2027 can be submitted from 1 December 2026 to 31 January 2027"
    text = f"Spring School May 12-16, 2027. {window}. The application deadline is 31 January 2027."
    assert [(a, b) for a, b, _ in _date_ranges(text)] == [(event, date(2027, 5, 16))]
    assert school_application_period(text, event) == (date(2026, 12, 1), date(2027, 1, 31), window)
    assert _all_deadlines(text, event) == [(date(2027, 1, 31), window)]
    assert school_application_period(window, date(2028, 5, 12)) is None
    assert school_application_period("Scholarship " + window, event) is None
    assert school_application_period(window + ". " + window, event) is None


@pytest.mark.parametrize("label", ["Selection deadline", "Decision deadline", "Deadline for notification"])
@pytest.mark.parametrize("year", ["", " 2027"])
def test_selection_by_home_institution_does_not_set_the_application_deadline(label, year):
    start = date(2027, 4, 5)
    decision = f"Apply through your home university. {label}: 21 January{year}."
    assert _all_deadlines(decision, start) == []
    actual = "Application deadline: 6 January 2027"
    assert _all_deadlines(decision + " " + actual, start) == [(date(2027, 1, 6), actual)]


def test_ordinal_deadline_needs_a_single_matching_edition():
    dates = "PhD Summer School, Madrid · 14–18 June 2027 "
    cutoff = "Application deadline: 15th of March"
    start = date(2027, 6, 14)
    assert _all_deadlines(dates + cutoff, start) == [(date(2027, 3, 15), cutoff)]
    for text in [cutoff, dates + "Priority " + cutoff, dates + cutoff + " 2026",
                 dates + cutoff + " and 20–22 July 2027", dates + cutoff + " " + cutoff]:
        assert _all_deadlines(text, start) == []
    assert _all_deadlines(dates + cutoff, date(2028, 6, 14)) == []
