"""A compulsory, mentored period gives a duration without inventing arrival dates."""
from datetime import date

import pytest

from research_school_radar.date_extraction import _all_deadlines
from research_school_radar.extract import extract_candidate
from research_school_radar.models import Page, Source


DAY = date(2026, 12, 25)
VISIT = "Students will come to River City, New Mexico for 10 weeks to work on a research project with a mentor."
CUTOFF = "All applications must be submitted by Sunday, January 24th, 2027"
ELIGIBILITY = ("To be eligible for the Solar REU 2027 program, you must be a U.S. citizen, national, "
               "or permanent resident, and enrolled as an undergraduate student pursuing a bachelor's degree.")


def call(visit=VISIT, *, extra="", url="https://solar.example.edu/reu/"):
    source = Source("River University", url, "1", "North America", "research_institute")
    title = "Solar REU Program"
    text = (f"{title} River University invites undergraduates to apply for a summer research experience. "
            f"{visit} {extra} Applications for the 2027 Solar REU program are now open! "
            f"Apply here! {CUTOFF} at 11:59 PM ET to be considered. {ELIGIBILITY}")
    return extract_candidate(Page(url, title, text, "", source, DAY), {}, as_of=DAY)


def test_mentored_research_visit_keeps_citizenship_and_exact_duration():
    row = call()
    assert row.type == "summer_research_programme"
    assert row.deadline == date(2027, 1, 24) and row.deadline_evidence == CUTOFF
    assert row.duration_days == 70 and row.duration_evidence == VISIT
    assert row.mode == "in-person" and row.mode_evidence == VISIT
    assert row.location == "River City, New Mexico"
    assert row.start_date is row.end_date is None and not row.flexible_research_dates
    assert row.eligibility == ELIGIBILITY
    assert row.funding_available is None


@pytest.mark.parametrize("text", [
    "Scholarship applications must be submitted by January 24th, 2027.",
    "Reference letters must be submitted by January 24th, 2027.",
    "All applications must be submitted by the office. Results arrive on January 24th, 2027.",
    "All applications must be submitted by January 24th.",
])
def test_only_general_explicit_submission_deadlines(text):
    assert not _all_deadlines(text)


@pytest.mark.parametrize("visit", [
    VISIT.replace("will come", "may come"),
    VISIT.replace("10 weeks", "8 to 10 weeks"),
    VISIT.replace("10 weeks", "17 weeks"),
    VISIT.replace("with a mentor", "on their own"),
    "Some " + VISIT, VISIT + " " + VISIT.replace("10 weeks", "6 weeks"),
    VISIT + " The rest of the program is remote.",
    VISIT + " Students select their own start dates.",
])
def test_optional_or_ambiguous_commitments_do_not_establish_duration(visit):
    candidate = call(visit)
    assert candidate is None or not candidate.duration_days


def test_calendar_dates_take_precedence_and_non_academic_postings_dont_qualify():
    specific = call(extra="Course dates: 1–8 July 2027.")
    assert specific.duration_days == 8 and specific.duration_evidence != VISIT
    assert not call(url="https://company.example.com/reu/").duration_days
