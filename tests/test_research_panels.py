from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_evidence import benefit_facts
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 30)
NAME = "University of Lakes Institute for Materials Summer Research Program"
ROOT = "https://materials.example.edu/students/"
SOURCE = Source(NAME, ROOT, "1", "North America", "research_training_provider",
                health_id="lakes", programme_key="lakes", follow_links=False)
LAB = """
<div>
<div role="button" id="summer" aria-controls="summer-entry">Summer Research Program [Application Open]</div>
<div role="region" id="summer-entry" aria-labelledby="summer">
<p>Application Closes: January 10th, 2027</p>
<a href="https://apply.interfolio.com/234">Application</a>
<p>Located in Lakes, this paid research program supports undergraduate students in materials.
All participants will conduct research in a University Lab.</p>
<p>The Institute for Materials at the University of Lakes invites students to apply.</p>
<p>Selected undergraduates will receive a stipend of $3,100 per month for nine weeks of full-time research.
The program covers housing costs.</p>
<li>Collaborate with their assigned program mentor on their research projects.</li>
<p>We welcome applications from full-time undergraduate students, including visitors.
Applicants must be at least 18 years old at the start of the program.</p>
<li>Application Opens: Monday, November 2, 2026</li>
<li>Application Deadline: Sunday, January 10, 2027 at 11:59PM PST</li>
<li>Decision Deadline: Thursday, February 4, 2027</li>
<li>Program Dates: June 21 – August 20, 2027</li>
<p>No, travel to and from Lakes, CA, is not covered by the program and is the responsibility of the student.</p>
</div></div>
"""
OTHER = """
<div>
<div role="button" id="lab" aria-controls="lab-entry">Academic Research Program [Application Opens July 2027]</div>
<div role="region" id="lab-entry" aria-labelledby="lab">
<p>Closed for the 2026 academic year. Application deadline: August 20th, 2027</p>
<p>Students pay $1,000 in fees.</p><a href="https://apply.interfolio.com/123">Application</a>
</div></div>
"""


def _rows(html, day=DAY):
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    p = Page(ROOT, "Undergraduate Research", text, html, SOURCE, day)
    with evaluation_date(day):
        return [apply_hard_filters(r, {}) for r in extract_with_programme_evidence([p], {})]


@pytest.mark.parametrize("html", [LAB + OTHER, OTHER + LAB])
def test_isolate_research_call_from_academic_year(html):
    row, = _rows(html)
    assert row.title == NAME and row.type == "summer_research_programme"
    assert row.location == "Lakes, CA" and row.mode == "in-person"
    assert row.start_date == date(2027, 6, 21) and row.end_date == date(2027, 8, 20)
    assert row.application_link.endswith("/234") and not row.fee
    assert row.deadline == date(2027, 1, 10) and "11:59PM PST" in row.deadline_evidence
    assert row.deadline_status == "open" and not row.failed_hard_conditions
    assert row.application_opens == date(2026, 11, 2)
    assert "$3,100 per month" in row.funding_evidence and row.funding_scope in html
    terms = financial_terms(row)
    assert terms.accommodation == "covered" and terms.travel_support == "not_covered"
    assert _rows(html, date(2026, 10, 30))[0].deadline_status == "not_open"
    assert _rows(html, date(2027, 1, 11))[0].deadline_status == "closed"


@pytest.mark.parametrize("html", [
    LAB + LAB, LAB + "Applications are now closed.", LAB + "Deadline extended.",
    LAB.replace('aria-labelledby="summer"', 'aria-labelledby="lab"'),
    LAB.replace("January 10th", "January 11th"), LAB.replace("January 10,", "January 11,"),
    LAB.replace("nine weeks", "ten weeks"), LAB.replace("mentor", "visitor"),
    LAB.replace("interfolio.com/", "interfolio.com.invalid/"), LAB.replace("<a ", "<a disabled "),
    LAB.replace("covers housing", "does not cover housing"), LAB.replace("Lakes, CA", "City, CA"),
])
def test_do_not_join_ambiguous_or_incomplete_panel(html):
    assert not _rows(html + OTHER)


def test_housing_costs_require_explicit_programme_payment():
    for text in ("Students pay housing costs.", "The program fee covers housing costs.",
                 "Only when funding is available, the program covers housing costs."):
        assert not any(f.benefit == "accommodation" and f.status == "covered" for f in benefit_facts(text))
