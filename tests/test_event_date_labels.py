from datetime import date
from pathlib import Path

import pytest

from research_school_radar.date_extraction import _date_ranges
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import load_yaml


HEADING = (
    "TNU Winter School 2027: Exploring Behavioural Neuroscience "
    "Workshop/Seminar / 08 Dec, 2026 Submitted by an editor on December 8, 2026 "
)
DATES = "Event Start date 15 Mar, 2027 09:00 CET Event End Date 19 Mar, 2027 17:00 CET"


def test_adjacent_event_labels_identify_the_school_dates_not_the_publication_timestamp():
    day = date(2026, 12, 28)
    source = Source("University", "https://example.edu/winter", "discovery", "global", "search_result")
    text = HEADING + DATES + (
        " Event Location Nijmegen, Netherlands. This is an in-person winter school. "
        "The registration deadline is 15 January 2027."
    )
    page = Page(source.url, "TNU Winter School 2027", text, "", source, day)
    profile = load_yaml(Path("config/profile.yaml"))
    with evaluation_date(day):
        row = apply_hard_filters(extract_candidate(page, profile), profile)
    assert (row.start_date, row.end_date, row.duration_days) == (date(2027, 3, 15), date(2027, 3, 19), 5)
    assert row.duration_evidence == DATES
    assert row.deadline == date(2027, 1, 15)
    assert "duration is uncertain" not in row.failed_hard_conditions
    assert not row.discovery_verified
    assert not _date_ranges(text, application_window=True)


def test_event_labels_also_support_full_month_names_and_colons():
    dates = "Event start date: May 31, 2028 10:30 UTC Event end date: June 6, 2028 16:45 UTC"
    assert _date_ranges("Marine Field School 2028 " + dates) == [(date(2028, 5, 31), date(2028, 6, 6), dates)]


@pytest.mark.parametrize("text", [
    DATES,
    HEADING.replace("School 2027", "School 2026") + DATES,
    HEADING.replace("School 2027", "School") + DATES,
    HEADING + "Registration " + DATES,
    HEADING + "Housing " + DATES,
    HEADING + "Track 2 " + DATES,
    HEADING + "Payment " + DATES,
    HEADING + DATES + HEADING + DATES,
    HEADING + DATES + " Event end date 21 Mar, 2027 12:00 CET",
    HEADING + DATES.replace("Event End Date", "Other programme Event End Date"),
    HEADING + DATES.replace("17:00 CET", "17:00 UTC"),
    HEADING + DATES.replace("09:00", "31:00"),
    HEADING + DATES.replace("15 Mar", "30 Feb"),
    HEADING + DATES.replace("19 Mar", "14 Mar"),
    HEADING + DATES.replace("19 Mar, 2027", "19 Mar, 2028"),
    HEADING + DATES.replace("2027 09:00", "09:00"),
])
def test_incomplete_competing_or_unrelated_event_labels_are_not_a_school_period(text):
    assert not _date_ranges(text)
