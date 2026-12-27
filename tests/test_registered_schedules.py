"""Fixed-date regressions from official research calls and their ambiguous neighbours."""
from datetime import date

import pytest
from bs4 import BeautifulSoup

from research_school_radar.date_extraction import _all_deadlines, _date_ranges, application_opening
from research_school_radar.extract import _applications_not_open, _extract_title, extract_candidate
from research_school_radar.location_extraction import _extract_location
from research_school_radar.models import Page, Source
from research_school_radar.programme_scope import research_cohort_evidence


DAY = date(2026, 12, 27)
YEAR = 2027


@pytest.mark.parametrize("statement,start,end", [
    ("For summer 2027, the program will begin on Monday, May 3 and run through Friday, August 20.", (5, 3), (8, 20)),
    ("A nine-week program in 2027, from May 24 through July 25.", (5, 24), (7, 25)),
    ("Program begins June 1, 2027 and ends August 15, 2027.", (6, 1), (8, 15)),
    ("2027 Summer School on Chemistry. The summer school is to take place from the 31st of May to the 4th of June.",
     (5, 31), (6, 4)),
    ("APPLICATION DEADLINE: March 01, 2027 START DATE: May 31, 2027 END DATE: July 02, 2027 COURSE PERIOD: Summer",
     (5, 31), (7, 2)),
    ("Location: Vienna/Austria 07 Jun 2027, 10:00 - 18 Jun 2027, 18:00 (GMT+2)", (6, 7), (6, 18)),
    ("19.07.2027 - 25.07.2027", (7, 19), (7, 25)),
])
def test_anchored_seasonal_period_retains_verbatim_evidence(statement, start, end):
    text = "Research Summer School. " + statement
    [(first, last, evidence)] = _date_ranges(text)
    assert (first, last) == (date(YEAR, *start), date(YEAR, *end))
    assert evidence in statement
    assert not _date_ranges(text, application_window=True)


@pytest.mark.parametrize("statement", [
    "For summer 2027, the program will begin on Friday, May 3 and run through Friday, August 20.",
    "A program in 2027, from May 24 through July 25, 2028.",
    "A program in 2027, from May 24 through July 25 or August 13.",
    "2027 Summer School on Chemistry. The winter school will take place from the 1st of May to the 4th of June.",
    "Applications start date: May 31, 2027 end date: July 02, 2027 course period: Summer",
    "Registration Location: Vienna/Austria 07 Jun 2027, 10:00 - 18 Jun 2027, 18:00",
    "Location: Vienna/Austria 07 Jun 2027, 10:00 - 18 Jun 2027, 33:00",
    "07.08.2027 - 08.09.2027",
    "17/07/2027 - 25.07.2027",
    "Program begins June 1, 2027 and ends June 9, 2027. Program begins July 1, 2027 and ends July 7, 2027.",
])
def test_no_year_borrowing_or_non_teaching_dates(statement):
    assert not _date_ranges("Research Summer School. " + statement)


def _page(html, title="Undergraduate Opportunities"):
    url = "https://example.edu/summer/"
    source = Source("University", url, "1", "North America", "summer_school", programme_key="cohort")
    return Page(url, title, " ".join(BeautifulSoup(html, "html.parser").stripped_strings), html, source, DAY)


WINDOW = "Applications for summer school will be accepted from Monday, January 25, 2027, through Monday, March 08, 2027"
SCHOOL = "Earth Sciences Summer School"


def test_admission_and_post_admission_windows_do_not_replace_teaching_dates_or_deadlines():
    timeline = ("Monday, January 25, 2027 Application open Monday, March 08, 2027 Application closes "
                "Friday, March 19, 2027 Applicants are notified Friday, March 19, 2027 Registration opens "
                "Friday, April 19, 2027 Registration closes Monday, May 17, 2027 – Friday, May 21, 2027")
    text = (f"{timeline}. {WINDOW}. Registration for accepted applicants will be open from "
            "Friday, March 19, 2027, through Friday, April 19, 2027.")
    page = _page(f"<h1>{SCHOOL}</h1><p>{text}</p>", SCHOOL)
    c = extract_candidate(page, {}, as_of=DAY)
    assert (c.start_date, c.end_date) == (date(2027, 5, 17), date(2027, 5, 21))
    assert c.deadline == date(2027, 3, 8)
    assert c.application_opens == date(2027, 1, 25)
    assert c.deadline_status == "not_open"
    assert c.deadline_evidence == c.opening_evidence == WINDOW
    assert extract_candidate(page, {}, as_of=c.application_opens).deadline_status == "open"


def test_year_in_window_must_match_teaching_year_and_unrelated_cutoffs_stay_separate():
    window = "Applications for the 2027 Summer School are accepted January 4 to February 8, 2027"
    cutoff = date(2027, 2, 8)
    assert _all_deadlines(window, date(2027, 6, 7)) == [(cutoff, window)]
    assert application_opening(window, cutoff) == (date(2027, 1, 4), window)
    assert not _all_deadlines(window, date(2028, 6, 7))
    assert not _all_deadlines("Scholarship " + window)
    assert not _all_deadlines(window.replace("January 4", "December 4"))
    assert not application_opening(window + ". Applications open January 5, 2027.", cutoff)
    assert not _applications_not_open("Application review will begin mid-January.")
    assert _applications_not_open("Applications will begin mid-January.")


HEADING = "Summer Research Experience for Undergraduates (REU)"
PERIOD = "June 14 - August 13, 2027 Application deadline: Friday, February 12, 2027"


def test_uniquely_dated_reu_heading_is_preferred_over_generic_opportunities():
    section = f"<h3>{HEADING}</h3><p>{PERIOD}</p>"
    other = "<h3>Academic Year Internship</h3><p>Application deadline: October 31, 2026</p>"
    head = "<main><h2>Undergraduate Opportunities</h2>"
    assert _extract_title(_page(head + section + other + "</main>")) == HEADING
    for ambiguous in (section + section, section.replace("h3>", "h4>"), section.replace(PERIOD, "") + other,
                      section + other.replace("October 31, 2026", "April 30, 2027")):
        assert _extract_title(_page(head + ambiguous + "</main>")) != HEADING


def test_director_section_is_not_a_programme_title():
    page = _page(f"<h2>Co-Directors of the {SCHOOL}</h2>", SCHOOL)
    assert _extract_title(page) == SCHOOL


@pytest.mark.parametrize("body", [
    "You will begin work in your mentor's Lab on Tuesday, 1 June.",
    "Accepted students will work closely with CMU faculty and researchers on research problems.",
    "We will provide undergraduate students with a collaborative research experience. "
    "Apply by listing at least two projects of interest.",
])
def test_reu_research_assignment_signals_do_not_grant_employment_or_alumni_coverage(body):
    lead = "Example University REU program. Apply by January 1, 2027. Ten weeks in June. "
    assert research_cohort_evidence(lead + body)
    for phrase in ("Previous summer alumni. ", "Company internship. ", "Employment. ", "For high school students. "):
        assert not research_cohort_evidence(lead + phrase + body)
    assert not research_cohort_evidence(lead.replace("REU program", "Company internship") + body)


@pytest.mark.parametrize("label,location", [
    ("Helsinki, Finland Duration: 31.05.", "Helsinki, Finland"),
    ("University, Nashville, Tennessee Organized by: Institute", "University, Nashville, Tennessee"),
    ("Vienna/Austria 07 Jun 2027, 10:00 - 18 Jun 2027, 18:00", "Vienna/Austria"),
    ("Situated between two mountain ranges and lying at an elevation of 7,200 feet", "Europe"),
])
def test_location_label_stops_at_adjacent_fact(label, location):
    assert _extract_location("", "Location : " + label, "Europe") == location


@pytest.mark.parametrize("payment", [
    "The deadline for payment is set for 9 July 2027",
    "Registration fee payment deadline: July 9, 2027",
    "Deadline for the tuition fee payment: 2027-07-09",
    "Payment deadline: July 9",
    "Fees must be paid before 9 July",
    "Payment is due by July 9",
])
def test_payment_cannot_establish_or_extend_the_application_deadline(payment):
    start = date(2027, 9, 14)
    assert _all_deadlines(payment, start) == []
    for call, cutoff in [("Deadline: 2 July 2027", 2), ("Application deadline: 12 July", 12)]:
        for text in (f"{call}. {payment}", f"{payment} {call}"):
            assert _all_deadlines(text, start) == [(date(2027, 7, cutoff), call)]
