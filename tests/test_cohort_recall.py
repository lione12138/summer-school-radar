from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 27)
PORTAL = "https://etap.nsf.gov/award/123/opportunity/456"
PROJECT = f"""
<h1>REU: Student Robotics</h1> Lake University.
Summer Research Experiences for Undergraduates.
This year's program will run from June 21 to August 27, 2027 on the main LU campus in Lake City, OR.
During the summer, students will work on specific research projects alongside graduate students and faculty.
All participants will receive a $7,000 stipend for the summer, plus a stipend for travel, housing, and food allowance.
The program covers the cost of the housing; however, local students may not qualify for on-campus housing.
Applications for the next REU program cycle are now open.
You can <a href="{PORTAL}">submit your application via the NSF ETAP tool</a>.
Applications will close on February 10th at 11:59pm Eastern Time.
Program Requirements Cumulative GPA above 3.0 US Citizen or Permanent Resident
Enrollment in an accredited college or university as an undergraduate in Fall 2027
Personal Health Insurance Application Components Two references.
Can I apply to the program if I am a high school student?
High school graduates who have been accepted at an undergraduate institution
but who have not yet started their undergraduate study are eligible to participate.
The summer 2027 program dates are Monday June 21 through Friday August 27.
The application review will begin on February 11, 2027.
Acceptance deadline for students is March 17, 2027.
"""
STAY = """
University of Lake City
<h1>RESEARCH EXPERIENCES FOR UNDERGRADUATES (REU)</h1><h1>DEPARTMENT OF PHYSICS</h1>
How to apply
The 2027 program will run from May 24 to July 30, 2027
You receive a stipend of $6000 (distributed in 3 payments). These funds could be taxable.
Travel to/from Lake City is covered up to $1000. We provide housing: in furnished campus apartments.
ELIGIBILITY To be eligible for this research opportunity you must be an undergraduate student.
Graduating seniors are not eligible for this program
Summer 2027 WAVES Deadline: February 13, 2027
Letter of Recommendation The deadline for letter submission is February 20, 2027.
However, there is one exception: you may graduate if enrolled for fall 2027 to continue your degree.
It is essentially a full-time job and is mentally demanding. You will be learning new research skills
and gaining substantial knowledge about your specific research topic.
You must arrive with the cohort on the scheduled start date and participate through the program’s final day.
"""


def page(html):
    source = Source("Lake University", "https://lake.example.edu/reu", "1", "North America",
                    "research_training_provider", programme_key="lake-reu")
    return Page(source.url, "Apply", clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, source, DAY)


def read(p, as_of=DAY):
    with evaluation_date(as_of):
        candidate = extract_candidate(p, {}, as_of=as_of)
        return apply_hard_filters(candidate, {}) if candidate else None


def test_yearless_close_is_paired_with_dated_review_and_not_acceptance():
    row = read(page(PROJECT))
    assert row.title == "REU: Student Robotics"
    assert row.deadline == date(2027, 2, 10)
    assert "11:59pm" in row.deadline_evidence and "February 11, 2027" in row.deadline_evidence
    assert row.application_link == PORTAL and row.location == "Lake City, OR"
    assert "Personal Health Insurance" in row.eligibility
    assert "$7,000" in row.funding_evidence and "may not qualify" in row.funding_scope
    local = replace(row, funding_scope="The program covers the cost of the housing; however, participants "
                    "whose home permanent address is within a 30-mile radius of the Lake campus "
                    "may not qualify for on-campus housing.")
    assert "$7,000" in local.financial_summary and "may not qualify" in local.financial_summary
    assert "津贴 $7,000" in financial_summary_zh(local) and "30 英里" in financial_summary_zh(local)
    assert read(page(PROJECT), date(2027, 2, 11)).deadline_status == "closed"


def test_reference_date_does_not_extend_student_call():
    row = read(page(STAY))
    assert row.deadline == date(2027, 2, 13)
    assert row.deadline_evidence == "Summer 2027 WAVES Deadline: February 13, 2027"
    assert row.location == "Lake City" and "must arrive" in row.mode_evidence
    assert "one exception" in row.eligibility and "fall 2027" in row.eligibility
    assert "up to $1000" in row.funding_evidence
    assert "$6000 stipend" in row.financial_summary and "up to $1000" in row.financial_summary
    assert "津贴 $6000 · 差旅报销上限 $1000" in financial_summary_zh(row)
    partial = replace(row, funding_evidence="Travel to/from Lake City is covered up to $1000.")
    assert "津贴 $1000" not in financial_summary_zh(partial)
    assert read(page(STAY), date(2027, 2, 14)).deadline_status == "closed"
    assert public_tier(row) == "funded"


@pytest.mark.parametrize("html", [
    PROJECT.replace("February 11", "February 12"),
    PROJECT.replace("February 11, 2027", "February 11, 2026"),
    PROJECT.replace("Fall 2027", "Fall 2028"),
    PROJECT.replace("are eligible to participate", "may apply"),
    PROJECT.replace("on the main LU campus", "in a museum"),
    PROJECT + " For high school students.",
    PROJECT + " Online attendance is optional.",
    PROJECT + " Application deadline: January 2, 2027.",
    STAY.replace("You must arrive", "You may arrive"),
    STAY.replace("research topic", "interests"),
    STAY.replace("February 20", "February 10"),
    STAY.replace("letter submission", "application submission"),
    STAY.replace("Summer 2027 WAVES", "Summer 2026 WAVES"),
    STAY + " The program is cancelled.",
])
def test_ambiguous_or_conflicting_student_terms_are_held(html):
    assert read(page(html)) is None


def test_recovery_is_reserved_for_fresh_registered_pages():
    p = page(PROJECT)
    assert not read(replace(p, source=replace(p.source, programme_key="")))
    assert not read(replace(p, stale_if_error=True))
    assert not read(replace(p, source=replace(p.source, layer="discovery")))
    assert not read(replace(p, url=p.url + "/archive"))
