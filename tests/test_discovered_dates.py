"""Single-edition date evidence from flattened official call pages."""
from datetime import date

import pytest

from research_school_radar.date_extraction import _all_deadlines, _date_ranges


TIMES = "Start date and time: 12 July 2028, 09:30 End: 17 July 2028, 16:00"


def test_adjacent_event_times_retain_both_labels():
    text = f"River Summer School 2028: Climate Science {TIMES} Location: Campus Hall"
    assert _date_ranges(text) == [(date(2028, 7, 12), date(2028, 7, 17), TIMES)]
    assert not _date_ranges(text, application_window=True)


@pytest.mark.parametrize("text", [
    "River Summer School 2027 " + TIMES,
    "River Summer School 2028 Registration period " + TIMES,
    "River Summer School 2028 Accommodation " + TIMES,
    "River Summer School 2028 " + TIMES.replace("End:", "Registration End:"),
    "River Summer School 2028 " + TIMES.replace("12 July", "32 July"),
    "River Summer School 2028 " + TIMES.replace("17 July", "11 July"),
    "River Summer School 2028 " + TIMES.replace("16:00", "29:00"),
    "River Summer School 2028 " + TIMES + " Valley Summer School 2028 " + TIMES,
])
def test_ambiguous_or_unrelated_times_are_not_teaching_windows(text):
    assert not _date_ranges(text)


@pytest.mark.parametrize("variant", ["Program Information", "Programme Details"])
def test_year_belongs_to_the_programme_dates_heading(variant):
    span = f"2028 {variant} Dates : May 25 – Jul. 9"
    text = f"Program details {span} Location: River Campus. Applications open: November 1, 2027."
    assert _date_ranges(text) == [(date(2028, 5, 25), date(2028, 7, 9), span)]
    assert not _date_ranges(text, application_window=True)


@pytest.mark.parametrize("span", [
    "2028 Calendar Dates: May 25 – Jul. 9",
    "2028 Program Information Application Dates: May 25 – Jul. 9",
    "2028 Program Information Dates: May 25 – Jul. 9, 2029",
    "2028 Program Information Dates: May 25 – Jul. 9 or Jul. 15 – Aug. 19",
    "2028 Program Information Dates: Dec 25 – Jan. 9",
    "2028 Program Information Dates: May 25 – Jul. 9 weeks",
    "2028 Program Information Dates: May 25 – Jul. 9 / Jul. 15 – Aug. 19",
    "Valley Summer School 2029: 2028 Program Information Dates: May 25 – Jul. 9",
    "2028 Program Information Dates: May 25 – Jul. 9 2029 Program Information Dates: May 12 – Jun. 11",
    "Application deadline for 2028 Program Information Dates: May 25 – Jul. 9",
    "Track 2: 2028 Program Information Dates: May 25 – Jul. 9",
])
def test_ambiguous_or_incomplete_heading_cannot_supply_a_year(span):
    assert not _date_ranges(span)


SCHOOL = "Coastal Summer School 2028. July 12–17, 2028. "
STEPS = ("You apply to the school in two steps: submit your application form. "
         "Have a referee send a recommendation letter. "
         "Both steps must be completed by February 10, 2028")


def test_single_two_step_application_keeps_its_joint_cutoff_and_context():
    assert _all_deadlines(SCHOOL + STEPS + ".", date(2028, 7, 12)) == [(date(2028, 2, 10), STEPS)]
    assert not _all_deadlines(SCHOOL + STEPS, date(2029, 7, 12))
    normal = "Application deadline: February 2, 2028"
    assert _all_deadlines(SCHOOL + normal + ". " + STEPS) == [(date(2028, 2, 2), normal)]


@pytest.mark.parametrize("text", [
    STEPS,
    SCHOOL + STEPS.replace("the school", "a travel grant"),
    SCHOOL + STEPS.replace("the school", "the 2029 school"),
    "Financial support. July 12–17, 2028. " + STEPS.replace("the school", "the foundation"),
    SCHOOL + STEPS.replace("application form", "booking form"),
    SCHOOL + STEPS.replace("recommendation letter", "payment"),
    SCHOOL + STEPS.replace("February 10", "August 10"),
    SCHOOL + STEPS.replace("February 10", "February 30"),
    SCHOOL + STEPS.replace("February 10, 2028", "February 10"),
    SCHOOL + STEPS + " for scholarship applicants.",
    SCHOOL + STEPS + ". " + STEPS,
    SCHOOL + "Another school: June 7-15, 2028. " + STEPS,
    SCHOOL + "Both steps must be completed by February 10, 2028.",
])
def test_unrelated_or_ambiguous_steps_do_not_supply_deadlines(text):
    assert not _all_deadlines(text, date(2028, 7, 12))
