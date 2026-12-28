"""A valid call can enter review while its mode of attendance is unresolved."""
from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 28)
CALLS = """
<title>Summer Research Opportunity | Lake University</title>
<h2>Data for Society - Summer Research Program Application</h2>
<p>The research experience in Data for Society is for undergraduates interested in computing.
The summer research program will run May 24, 2027 through July 30, 2027
and offers a stipend, housing, and travel support.
The program is open to eligible students from partner campuses across disciplines.
Applications for Summer 2027 will open on November 15, 2026 , with a
<strong>February 1, 2027 due date</strong>, with a reference letter required shortly after.</p>
<a href="https://forms.example.edu/1">STUDENT APPLication</a>
<h2>Data for Society - Faculty Call for Proposals</h2>
<p>We seek faculty partners interested in serving as research mentors during summer 2027.
Faculty are welcome to submit computing projects for consideration.
The call for proposal application for Summer 2027 application opened on October 7, 2026,
with a deadline of January 15, 2027.</p>
<a href="https://forms.example.edu/2">FACULTY PROPOSAL Form</a>
<h2>2026 Fellows</h2><p>Virtual Reality for Primary Education</p>
"""
SCHOLARS = """
<title>Summer Research Program | Lake University</title>
<h1>Summer Research Program</h1>
<li>Program length: 9 weeks</li>
<li>Program dates: June 14 – August 13, 2027</li>
<li>The Summer Research Program is open to students who have completed their first year of college.
Students who graduate before the start are not eligible to apply.</li>
A limited number of paid and unpaid internships will be awarded based on available funding.
Our Summer Scholars Program offers undergraduate students the opportunity to engage in physics research across labs.
Scholars gain hands-on research experience across disciplines. Through immersive research experiences,
mentorship, and career development, scholars learn new skills.
We hold a research symposium where each scholar will give a short presentation on their research completed
during the program.
<h2>How to apply</h2>
<p>Applications open December 1, 2026.</p>
<p>Application deadline: February 15, 2027.</p>
"""
GROUPS = """
<title>Research Experiences for Undergrads | Lake University</title>
<h1>Quantum REU</h1>
Lake University offers a new REU program in Physics. The Q-REU fellows will be mentored by
a Lake faculty in quantum optics and will be offered the opportunity to perform research in photonics.
<li>Program Start Date: May 24, 2027</li>
<li>Program End Date: July 30, 2027</li>
<li>Program Length: 10 weeks</li>
<li>Application Deadline: March 1, 2027</li>
Applicants should list 1-3 groups of interest and read the eligibility and support information
for the corresponding groups listed below.
<a href="https://forms.example.edu/apply">APPLY NOW &gt;&gt;</a>
Project topics include hybrid integrated silicon chips, flexible quantum simulation.
One group offers a stipend.
"""


def page(html):
    source = Source("Lake Research", "https://lake.example.edu/summer", "1", "North America",
                    "research_training_provider", programme_key="lake-summer")
    soup = BeautifulSoup(html, "html.parser")
    return Page(source.url, soup.title.string, clean_space(soup.get_text(" ")), html, source, DAY)


def read(html, day=DAY):
    with evaluation_date(day):
        row = extract_candidate(page(html), {}, as_of=day)
        return apply_hard_filters(row, {}) if row else None


def test_parallel_faculty_call_cannot_set_student_deadline_or_priority():
    row = read(CALLS)
    assert row.title == "Data for Society - Summer Research Program"
    assert row.deadline == date(2027, 2, 1) and row.deadline_status == "open"
    assert "February 1, 2027 due date" in row.deadline_evidence and "January" not in row.deadline_evidence
    assert "partner campuses" in row.eligibility and "undergraduates" in row.eligibility
    assert row.funding_available and row.funding_evidence in page(CALLS).text
    assert read(CALLS, date(2026, 11, 14)).deadline_status == "not_open"
    assert read(CALLS, date(2027, 2, 1)).deadline_status == "open"
    assert read(CALLS, date(2027, 2, 2)).deadline_status == "closed"


@pytest.mark.parametrize("html, cutoff, condition", [
    (GROUPS, date(2027, 3, 1), "corresponding groups"),
    (SCHOLARS, date(2027, 2, 15), "not eligible to apply"),
])
def test_individual_or_conditional_support_is_not_a_general_offer(html, cutoff, condition):
    row = read(html)
    assert row.deadline == cutoff and condition in row.eligibility
    assert row.funding_available is None and not (row.funding_type or row.funding_evidence)
    assert row.funding_scope and row.funding_scope in page(html).text
    assert row.financial_access_status == "unresolved"


@pytest.mark.parametrize("html", [CALLS, GROUPS, SCHOLARS])
def test_intake_stays_unpublished_without_participant_attendance_evidence(html):
    row = read(html)
    assert row.type == "summer_research_programme" and row.organizer == "Lake University"
    assert row.mode == "uncertain" and not row.mode_evidence
    assert "in-person status is uncertain" in row.failed_hard_conditions and public_tier(row) == ""
    assert row.application_link == page(html).url
    p = page(html)
    assert not extract_candidate(replace(p, stale_if_error=True), {})
    assert not extract_candidate(replace(p, source=replace(p.source, programme_key="")), {})


@pytest.mark.parametrize("html", [
    CALLS.replace("February 1, 2027", "February 1, 2028"),
    CALLS.replace("November 15, 2026", "February 2, 2027"),
    CALLS.replace("mentors during summer 2027", "mentors during summer 2026"),
    CALLS.replace("projects for consideration", "lecture proposals"),
    CALLS.replace("Data for Society - Faculty", "Another Programme - Faculty"),
    CALLS.replace('href="https://forms.example.edu/1"', 'hidden href="https://forms.example.edu/1"'),
    CALLS.replace("STUDENT APPLication", "Teaching opportunity"),
    CALLS + " Student application deadline: February 15, 2027.",
    CALLS + " Virtual attendance is possible.",
    CALLS + " Applications are not open.",
    GROUPS.replace("mentored", "employed"),
    GROUPS + " No mentorship provided.",
    GROUPS.replace("10 weeks", "8 weeks"),
    GROUPS.replace("APPLY NOW", "More information"),
    GROUPS + " Teaching is hybrid.",
    GROUPS + " Flexible start dates.",
    GROUPS + " Corporate internships available.",
    SCHOLARS.replace("mentorship", "planning"),
    SCHOLARS.replace("each scholar will give", "staff will give"),
    SCHOLARS.replace("Application deadline", "Faculty application deadline"),
    SCHOLARS + " Applications closed.",
    SCHOLARS + " Summer 2026 intake.",
    SCHOLARS + " High school students can also apply.",
])
def test_incomplete_or_conflicting_intakes_are_rejected(html):
    assert read(html) is None
