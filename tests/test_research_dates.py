from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.filter import apply_hard_filters
from research_school_radar.extract import _extract_candidate
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import deterministic_record_issues
from research_school_radar.research_intake import recover_intake, research_intake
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


PLACEMENT = """
<h2>Summer Research Internship Program</h2> Applications are now open!
Example Science is offering summer 2027 research internship opportunities in Online Corpora.
<a href="https://example.edu/forms/student"><input type="button" value="Apply here"></a>
The interns are paired with research teams working on individual research projects.
Research Internship Period: The internships will start on May 24th, 2027 and end on July 30th, 2027.
Location: The internship takes place at the University of Example campus in West City, Vermont USA.
Internship Stipend: Interns receive a $5,200 stipend over the 10-week program.
Additionally, on-campus housing is provided at no cost and interns receive a daily food allowance.
Interns also receive a travel grant up to the amount of $1500; our team members will assist in planning travel to and from Vermont.
Eligibility: Applicants must be US citizens or permanent residents enrolled in a college or university.
Application Procedure: Applications are due January 6th, 2027 at 11:59 pm ET.
Selection and placement of students will take place in January of 2027. Interviews follow in February."""
HEADING = f"""
<h1>NSF REU Site: ABC EARTH 2027</h1><h1>1 June – 6 August</h1><h1>ABC, West City, MD</h1>
<p>Our in-person summer research internships involve scientific projects in earth sciences.
Students contribute meaningfully to research projects led by faculty from several departments.
Research projects and cohort activities take place at the University of Example in West City, Maryland.</p>
<p>Program Benefits: 10-week summer research $7,000 stipend Travel (up to $400 travel allowance)
and ABC housing provided Accommodation will be provided in ABC apartments.</p>
<p>Meals will not be provided or covered by the program.</p>
<h2>REU Eligibility</h2> Applicants must be U.S. citizens or permanent residents of the U.S.
Deadline for Application: February 12, 2027. How to Apply Go to <a href="{APPLY}">{APPLY}</a> to apply."""


def _research_page(body, title="Example Undergraduate Research Internships", notice=""):
    page = _page(body, notice)
    original = page.title
    return replace(page, title=title, source=replace(page.source, name=title),
                   text=page.text.replace(original, title), html=page.html.replace(original, title))


def _prior(page):
    with evaluation_date(DAY):
        return _extract_candidate(page, PROFILE, as_of=DAY, verified_intake=False)


def test_explicit_placement_uses_the_research_campus_not_selection_dates_or_dorms():
    page = _research_page(PLACEMENT)
    before = _prior(page)
    row, tier = _result(page)
    assert before.mode == "in-person" and before.location == "North America" and not before.start_date
    assert tier == "funded" and row.deadline == before.deadline == date(2027, 1, 6)
    assert row.start_date == date(2027, 5, 24) and row.end_date == date(2027, 7, 30)
    assert row.location == "University of Example campus in West City, Vermont USA"
    assert row.organizer == "Example Science"
    assert row.mode_evidence.startswith("Location:") and row.application_link == "https://example.edu/forms/student"
    assert before.funding_evidence in row.funding_evidence
    assert "$5,200 stipend" in row.financial_summary and "Travel up to $1500" in row.financial_summary
    assert "每日餐补" in stipend_terms(row).zh and financial_terms(row).meals == "unknown"
    assert not stipend_terms(replace(row, funding_scope="For selected applicants only."))
    assert not recover_intake(page, [], replace(before, location="Other campus"))
    assert not recover_intake(page, [], replace(before, deadline=date(2027, 1, 7)))
    assert not recover_intake(page, [], replace(before, funding_scope="Only conditional support."))


def test_year_must_belong_to_the_adjacent_reu_heading():
    page = _research_page(HEADING, "NSF Funded EARTH REU Site")
    row, tier = _result(page)
    assert tier == "funded" and row.deadline == date(2027, 2, 12)
    assert row.start_date == date(2027, 6, 1) and row.end_date == date(2027, 8, 6)
    assert row.duration_evidence == "NSF REU Site: ABC EARTH 2027 1 June – 6 August"
    assert row.application_link == APPLY and row.location == "West City, Maryland"
    assert "$7,000 stipend" in row.financial_summary and "Travel up to $400" in row.financial_summary
    assert "餐食自理" in stipend_terms(row).zh and financial_terms(row).meals == "not_covered"
    assert not stipend_terms(replace(row, duration_days=42))
    for body in (HEADING.replace("2027</h1>", "</h1>"), HEADING.replace("2027</h1>", "2026</h1>"),
                 HEADING.replace("<h1>1 June", "<h2>Housing dates</h2><h1>1 June"),
                 HEADING.replace("ABC apartments", "XYZ apartments"), HEADING.replace("ABC housing", "XYZ housing")):
        assert not recover_intake(_research_page(body, page.title), [], _prior(page))


@pytest.mark.parametrize(("old", "new"), [
    ("Location: The internship", "Location: Housing"),
    ("research teams", "nonresearch teams"),
    ("10-week", "6-week"),
    ("July 30th, 2027", "July 30th, 2028"),
    ("summer 2027", "summer 2025"),
    ("https://example.edu/forms/student", "https://example.edu.other.edu/forms/student"),
    ("https://example.edu/forms/student", "javascript:alert(0)"),
    ("<h2>", '<a href="https://example.edu/forms/two">Apply here</a><h2>'),
    ("<h2>", '<form action="https://other.example.edu/apply"></form><h2>'),
    ("Applications are now open!", "Applications are now closed."),
    ("Applications are now open!", "Housing is conditional."),
    ("Applications are now open!", "Travel is not covered."),
    ("Applications are now open!", "This is a remote opportunity."),
    ("Applications are now open!", "Application deadline January 5, 2027."),
    ("Applications are now open!", "The program is online."),
    ("on-campus housing is provided", "on-campus housing is not provided"),
])
def test_prior_attendance_or_a_stipend_alone_cannot_establish_the_period(old, new):
    assert old in PLACEMENT
    assert not recover_intake(_research_page(PLACEMENT.replace(old, new)), [], _prior(_research_page(PLACEMENT)))
