from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import deterministic_record_issues
from research_school_radar.research_intake import research_intake
from research_school_radar.run_date import evaluation_date
from research_school_radar.stipend_terms import stipend_terms
from research_school_radar.utils import clean_space, load_yaml

ROOT = "https://research.example.edu/summer/"
APPLY = "https://etap.nsf.gov/award/1000/opportunity/2000"
DAY = date(2026, 12, 29)
PROFILE = load_yaml(Path("config/profile.yaml"))

NUMERIC = f"""
<h2>REU Site: Example Undergraduate Research Experiences in Biology (LAB-S)</h2>
<p>Our 2027 summer program dates: 05/23/2027 - 07/31/2027</p>
<a href="{APPLY}">Click here to apply</a>
<p>The Example Undergraduate Research Experiences in Biology (LAB-S) is a 10-week immersive
research program that introduces undergraduates to plant biology.</p>
<p>Undergraduate researchers participating in the LAB-S program are provided a $7,000 stipend,
a $1,250 meal allowance, on-campus housing, and travel to/from the Example University West City campus.</p>
<p>Each LAB-S program faculty mentor supervises one student.</p>
<ul><li>Receive individualized research experiences with hypothesis-driven research projects.</li></ul>
<h2>Apply</h2><a href="{APPLY}">Apply Here</a>
<h4>Eligibility</h4>
<ul><li>Applicants must be enrolled in a US college;</li><li>Applicants must be U.S. citizens or permanent
residents;</li><li>Applicants must have one semester left after completing the LAB-S program (December 2027).</li></ul>
<h4>Deadline</h4><p>Applications are due by February 28th, 2027, 11:59 pm ET.</p>"""
NAMED = """
<p>Close interactions between the participants and their faculty mentors provide guidance and feedback
throughout the program. Students present their research accomplishments and their REU outcomes.</p>
<p>Each participant in the EX Chemistry REU Program receives a competitive stipend plus
full room and board and a travel allowance, a total value of approximately $10,000.</p>
<ul><li>&gt; Program Dates</li><li>Start: May 24, 2027</li><li>End: July 30, 2027</li>
<li>&gt; Application Deadline</li><li>March 1, 2027 11:59 PM</li></ul>"""


def _page(body, notice=""):
    title = "Undergraduate Research" if "REU Site:" in body else "Program Details | Chemistry REU"
    name = "LAB-S Undergraduate Research Program" if "REU Site:" in body else "Chemistry REU"
    source = Source("Example University " + name, ROOT, "1", "North America", "research_training_provider",
                    health_id="example-lab", programme_key="example-lab", follow_links=False)
    html = f"<title>{title}</title>{notice}<main>{body}</main>"
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(ROOT, title, text, html, source, DAY)


def _result(page, when=DAY):
    with evaluation_date(when):
        candidate, = extract_with_programme_evidence([page], PROFILE)
        row = apply_hard_filters(candidate, PROFILE)
        for field in ("duration_evidence", "mode_evidence", "funding_evidence", "deadline_evidence"):
            if quote := getattr(row, field):
                assert quote in page.text and row.evidence_sources[field] == ROOT
        assert not deterministic_record_issues(row)
        return row, public_tier(row)


def test_us_numeric_calendar_requires_identified_project_and_residential_benefits():
    page = _page(NUMERIC)
    row, tier = _result(page)
    assert row.start_date == date(2027, 5, 23) and row.end_date == date(2027, 7, 31)
    assert row.deadline == date(2027, 2, 28) and row.duration_days == 70
    assert row.organizer == "Example University" and row.location == "Example University West City campus"
    assert row.application_link == APPLY and "permanent residents" in row.eligibility
    assert "$7,000 stipend" in row.funding_evidence and "$1,250 meal allowance" in row.funding_evidence
    assert row.mode == "in-person" and tier == "funded"
    with evaluation_date(date(2027, 3, 1)):
        assert not any(public_tier(apply_hard_filters(c, PROFILE))
                       for c in extract_with_programme_evidence([page], PROFILE))
    assert not research_intake(replace(page, stale_if_error=True))
    assert not research_intake(replace(page, source=replace(page.source, layer="discovery")))


def test_split_start_end_and_deadline_are_review_only_without_a_venue():
    page = _page(NAMED)
    row, tier = _result(page)
    assert row.start_date == date(2027, 5, 24) and row.end_date == date(2027, 7, 30)
    assert row.deadline == date(2027, 3, 1) and row.mode == "uncertain" and not tier
    assert row.funding_evidence.endswith("travel allowance") and "$10,000" not in row.financial_summary
    assert not research_intake(_page(NAMED.replace("End:", "</ul><ul>End:")))


def test_meal_allowance_is_separate_from_stipend_and_does_not_imply_full_board():
    row, _ = _result(_page(NUMERIC))
    terms = financial_terms(row)
    assert (terms.accommodation, terms.meals, terms.travel_support) == ("covered", "unknown", "offered")
    assert "$7,000 stipend" in row.financial_summary and "$1,250 meal allowance" in row.financial_summary
    assert "餐补 $1,250" in stipend_terms(row).zh
    for change in (dict(funding_scope="Travel is conditional."), dict(organizer="Other University"),
                   dict(location="Other campus"), dict(title="Research (OTHER)"), dict(fee="$500")):
        assert not stipend_terms(replace(row, **change))


@pytest.mark.parametrize(("old", "new"), [
    ("05/23/2027", "05/09/2027"), ("07/31/2027", "07/10/2027"),
    ("07/31/2027", "07/32/2027"), ("05/23/2027", "05/23/2028"),
    ("2027 summer", "2026 summer"), ("10-week", "8-week"),
    ("February 28th", "June 28th"), ("<h4>Deadline", "<h4>Priority Deadline"),
    ("LAB-S program are provided", "OTHER program are provided"),
    ("are provided", "may be provided"), ("faculty mentor", "coordinator"),
    ("Receive individualized", "Optional individualized"),
    ("Example University West", "Another University West"),
    (APPLY, "https://other.example.edu/apply"),
    ("<h2>Apply", '<a href="https://other.example.edu/apply">Apply</a><h2>Apply'),
])
def test_ambiguous_or_inconsistent_terms(old, new):
    assert old in NUMERIC
    assert not research_intake(_page(NUMERIC.replace(old, new)))


@pytest.mark.parametrize("notice", [
    "Applications are now closed.", "Virtual only.", "Housing is conditional.", "Program fee $500.",
    "Application deadline March 15, 2027.", "Program dates: May 11 - June 19, 2027.",
    "Scholarship available.", "Travel is not covered.", "Applications open January 1, 2027.",
    "Applications for summer 2027 open March 1, 2027.", "Applications are no longer accepted.",
    "Benefits are not guaranteed.", "Programme starts May 30, 2027.", "Participants pay their own expenses.",
])
def test_conflicting_announcements_outside_main_content(notice):
    assert not research_intake(_page(NUMERIC, notice))
