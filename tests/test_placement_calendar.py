"""A missing year requires an independent, dated application for the same placement."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.stipend_terms import stipend_terms
from research_school_radar.utils import clean_space, load_yaml


PROFILE = load_yaml(Path("config/profile.yaml"))
TODAY = date(2026, 12, 29)
ROOT = "https://training.example.edu/undergraduate/"
FORM = "https://forms.gle/SyntheticTestLink"
LAB = f"""<h1>Materials Science and Engineering REU</h1>
<p>This 10-week undergrad research program, running from May 17-July 23 at the University of Lakes,
gives you the chance to perform research and study materials.
You'll also receive hands-on training in nanotechnology in a cleanroom environment.</p>
<p>Each REU project is designed with the individual participant's background and goals in mind.
We'll work with you to find a mentor and project that fits you.</p>
<h3>How to Apply</h3><p>Applications for the summer 2027 REU program will open on Dec. 1 and
will be due on Jan. 31, 2027. The first round of selected students will be notified on Feb. 15,
2027 and have 3 weeks to respond. If needed, a second round of selection notifications will be sent
on March 15, 2027.</p><a href="{FORM}">Apply Now</a>
<h3>Participant Resources</h3><ul><li>An $5,500 stipend upon successful completion of the REU.</li>
<li>Housing in UL student dorms. Participants will be housed in single or double rooms in the same building.</li>
<li>Partial meal allowance. Dining options on campus are limited during the summer, but participants will
receive a small allowance for meals on campus.</li><li>Allowance for travel funds up to $700 roundtrip
(either by land or air) to attend the REU.</li>
<li>Mentors will receive a $400 stipend for purchasing materials and supplies that are necessary for the research project.</li>
<li>Focused mentorship with a UL faculty member who works closely with participants to help them progress.</li></ul>
<h3>Eligibility</h3>Must be enrolled in an undergraduate degree program in science or engineering.
NSF funding is for U.S. citizens, permanent residents or U.S. nationals. No minimum GPA to apply.
<h3>Application Requirements</h3>Use the <a href="{FORM} ">online application</a>."""
SCHOLARS = """<h1>SE Scholars Program</h1>
The SE Scholars Program offers mentored undergraduate summer research.
<table><caption>2027 Program Dates</caption>
<tr><th>Program</th><th>Program Dates</th><th>Application Opens</th><th>Application Closes</th></tr>
<tr><td>SE Scholars</td><td>June 21 - August 13</td><td>late December 2026</td><td>February 1, 2027</td></tr>
</table><h2>Benefits</h2>Benefits: Length: 8 weeks Scholarship/stipend: $2,000 Housing: Housing support included.
Spend 30 hours on activities overseen by a Lakes University faculty member.
Devote at least 30 hours a week to a research project that is supervised by a faculty mentor
<h2>Eligibility</h2>Full-time Lakes University undergraduate students
Participants may not graduate before the end of the program. Any citizenship status. Minimum GPA 2.7.
<h2>Faculty Research Mentor</h2>Contact our faculty about projects.
<h2>Application</h2>The application period for Summer 2027 SE Scholars will open in late December 2026!
The deadline to apply is February 1st , 2027 , 11:59 PM.
<a href="https://lakes.academicworks.com/opportunities/1234">Apply here</a>"""
TARGET = "https://example.edu/redcap/surveys/?s=EXAMPLE"
INSTITUTE = f"""<h1>Summer Computing Research Institute</h1>
<h2>2027 SCRI program dates: 6/7/2027 - 7/30/2027</h2>
<h2>The application will open from 11/1/2026 to 1/22/2027</h2>
<h2><a href="{TARGET}">APPLY HERE!</a></h2><h2>Description of the Program</h2>
The Summer Computing Research Institute (SCRI) is an 8-week intensive summer program.
Students will matriculate at their institution in the fall of 2026.
Participants will receive hands-on research training and mentored research experiences at Lakes University.
The program will take place at Lakes University campuses in City; PA.
<ul><li>Stipend of at least $3,500</li></ul>
<h2>Who is eligible to apply?</h2>To apply to the Summer Computing Research Institute students must be
enrolled at Lakes University in Fall 2027 and commit to work full-time for 8 consecutive weeks.
<h2>How do I apply?</h2><h2>Application will open from 11/1/2026 to 1/22/2027 -
<a href="{TARGET}">APPLY HERE!</a></h2>"""


def _page(body):
    title = BeautifulSoup(body, "html.parser").h1.get_text(strip=True)
    if title.endswith(" REU"):
        name = f"University of Lakes {title}"
        title += " : University of Lakes, Ohio"
    elif title.endswith(" Scholars Program"):
        name, title = "Lakes University SE Scholars Summer Research Program", "SE Scholars Index"
    else:
        name = "Lakes Center " + title
        title += " | Lakes Center"
    source = Source(name, ROOT, "1", "North America", "research_training_provider",
                    health_id="lakes", programme_key="lakes", follow_links=False)
    html = f"<title>{title}</title><main>{body}</main>"
    return Page(ROOT, title, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, source, TODAY)


def _record(body, day=TODAY):
    p = _page(body)
    with evaluation_date(day):
        row, = extract_with_programme_evidence([p], PROFILE)
        row = apply_hard_filters(row, PROFILE)
        for quote in (row.duration_evidence, row.deadline_evidence, row.funding_evidence, row.eligibility):
            assert quote and quote in p.text
        return row, public_tier(row)


def test_future_selection_notices_are_not_closure_notices():
    row, tier = _record(LAB)
    assert tier == "competitive" and row.application_link == FORM
    assert row.start_date == date(2027, 5, 17) and row.end_date == date(2027, 7, 23)
    assert row.application_opens == date(2026, 12, 1) and row.deadline == date(2027, 1, 31)
    assert "selection notifications" not in row.deadline_evidence
    assert row.location == "University of Lakes" and row.mode == "in-person"
    assert "U.S. nationals" in row.eligibility and row.funding_scope in row.eligibility
    assert "$5,500 stipend on completion" in row.financial_summary and "$400" not in row.financial_summary
    assert "Partial meal" in row.financial_summary and "差旅补助上限 $700" in stipend_terms(row).zh
    assert not stipend_terms(replace(row, funding_scope=""))
    assert _record(LAB, date(2026, 11, 30))[0].deadline_status == "not_open"
    assert not _record(LAB, date(2027, 2, 1))[1]


def test_table_calendar_checks_year_and_never_converts_housing_into_residence():
    row, tier = _record(SCHOLARS)
    assert not tier and row.mode == "uncertain"
    assert row.start_date == date(2027, 6, 21) and row.end_date == date(2027, 8, 13)
    assert not row.application_opens and "11:59 PM" in row.deadline_evidence
    assert "GPA 2.7" in row.eligibility and "Housing support" in row.financial_summary


def test_conflicting_matriculation_years_block_publication_even_with_a_complete_window():
    row, tier = _record(INSTITUTE)
    assert not tier and row.source_conflicts and row.application_link == TARGET
    assert row.deadline == date(2027, 1, 22) and row.application_opens == date(2026, 11, 1)
    assert row.duration_days == 54 and row.financial_summary == "Stipend of at least $3,500"


@pytest.mark.parametrize("body,old,new", [
    (LAB, "summer 2027", "summer 2028"), (LAB, "Jan. 31", "Jan. 32"),
    (LAB, "10-week", "7-week"), (LAB, "Dec. 1", "Feb. 1"),
    (LAB, "March 15", "January 15"), (LAB, "Feb. 15", "June 15"),
    (LAB, "selection notifications will be sent", "selection notifications were sent"),
    (LAB, "online application", "online course"),
    (LAB, "Focused mentorship", "Optional mentorship"),
    (LAB, "Housing in UL", "Housing in XY"),
    (LAB, "NSF funding is", "NSF funding may be"),
    (LAB, ' ">online', 'x">online'),
    (LAB, "How to Apply", "Applications are closed. How to Apply"),
    (LAB, "How to Apply", "The program begins in April. How to Apply"),
    (LAB, "How to Apply", "Students are responsible for all housing. How to Apply"),
    (LAB, "How to Apply", "Only selected students receive housing. How to Apply"),
    (LAB, "How to Apply", '<a href="https://elsewhere.example.org">Apply here</a> How to Apply'),
    (LAB, "How to Apply", "Tuition $500. How to Apply"),
    (LAB, "How to Apply", "This program is remote. How to Apply"),
    (LAB, "How to Apply", "Applications will open on January 5. How to Apply"),
    (SCHOLARS, "2027 Program Dates", "2028 Program Dates"),
    (SCHOLARS, "February 1st", "February 2nd"),
    (SCHOLARS, "SE Scholars</td>", "Other Scholars</td>"),
    (SCHOLARS, "8 weeks", "9 weeks"),
    (INSTITUTE, "11/1/2026", "9/1/2025"), (INSTITUTE, "7/30/2027", "7/10/2027"),
    (INSTITUTE, "6/7/2027", "7/6/2027"),
    (INSTITUTE, "1/22/2027 -", "1/24/2027 -"),
])
def test_unverified_period_or_contradiction_never_supplies_dates(body, old, new):
    assert old in body
    row = extract_candidate(_page(body.replace(old, new)), PROFILE, as_of=TODAY)
    assert not row or not row.start_date
