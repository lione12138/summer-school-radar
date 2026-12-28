"""Evidence must belong to the same residential URE, including its banner call."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.filter import apply_hard_filters
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.residential_research import residential_research
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml


ROOT = "https://ocean.example.org/research/ure/"
PORTAL = "https://ocean.smapply.org/prog/ocean_ure_applicants/"
TODAY = date(2026, 12, 29)
PROFILE = load_yaml(Path("config/profile.yaml"))
CALL = "Applications for the 2027 Ocean URE program are now open, and are due February 15th."
BODY = f"""<nav>Virtual Learning | Corporate internships</nav>
<div><h1>Ocean Undergraduate Research Experiences</h1>
<p>{CALL}</p><a href="{PORTAL}">Apply now!</a></div>
<main><h2>Ocean Undergraduate Research Experiences (URE)</h2>
<p>The Ocean URE Summer season will run from May 25 – July 30, 2027.</p>
<p>This program offers a residential research experience for undergraduates under the
mentorship of Ocean scientists. Interns will participate in scientific projects with their mentors.</p>
<h3>Eligibility</h3><ul><li>Citizens or permanent residents only.</li>
<li>Currently enrolled* in a degree program (full-time or part-time) leading to a baccalaureate degree.</li>
<li>Available for the full duration of the program, from May 25 to July 30, 2027.</li></ul>
<h3>Stipends, Travel &amp; Housing</h3><p>Students participating in the Ocean URE Program receive:</p>
<ul><li>Earn a $6000 stipend over a 10 week period.</li>
<li>Free housing in a local dormitory (North Coast) or a housing stipend (South Coast).</li></ul>
<p>This info session will be held via Zoom.</p></main>
<p>Applicants must complete the online application form.</p>"""


def _page(body=BODY):
    title = "Ocean URE Internships | Ocean Laboratory"
    src = Source("Ocean Laboratory Undergraduate Research Experiences", ROOT, "1", "North America",
                 "research_training_provider", health_id="example-ure", programme_key="example-ure", follow_links=False)
    html = f"<title>{title}</title>{body}"
    return Page(ROOT, title, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, src, TODAY)


@pytest.mark.parametrize("portal", [PORTAL, ROOT + "apply/"])
def test_banner_year_supplies_deadline_only_for_same_named_residential_project(portal):
    page = _page(BODY.replace(PORTAL, portal))
    with evaluation_date(TODAY):
        row, = extract_with_programme_evidence([page], PROFILE)
        row = apply_hard_filters(row, PROFILE)
        assert public_tier(row) == "funded" and row.type == "summer_research_programme"
        assert row.mode == "in-person" and "residential" in row.mode_evidence
        assert "Coast" not in row.location and row.duration_days == 67
        assert row.deadline == date(2027, 2, 15) and row.deadline_evidence == CALL
        assert row.application_link == portal and "permanent residents" in row.eligibility
        assert "baccalaureate" in row.eligibility and "$6000" in row.funding_evidence
        assert row.fee_eur is None
        for field in ("duration_evidence", "deadline_evidence", "mode_evidence", "funding_evidence"):
            assert getattr(row, field) in page.text and row.evidence_sources[field] == ROOT
    assert "$6000 total stipend" in row.financial_summary
    assert "津贴共计 $6000" in financial_summary_zh(row)
    with evaluation_date(date(2027, 2, 16)):
        assert not public_tier(apply_hard_filters(row, PROFILE))


@pytest.mark.parametrize(("before", "after"), [
    ("2027 Ocean", "2026 Ocean"), ("2027 Ocean", "2027 Island"), ("2027 Ocean", "Ocean"),
    ("February 15th.", "February 29th."), ("February 15th.", "August 1st."),
    ("February 15th.", "February 15th, 2028."), ("now open", "closed"),
    ("residential", "optional residential"), ("Ocean scientists", "local employers"),
    ("will participate", "may participate"), ("Ocean URE Summer", "Island URE Summer"),
    ("to July 30", "to July 15"), ("a 10 week", "an 8 week"),
    ("Program receive", "Program may receive"), ("Students participating", "Only students participating"),
    ("<main>", '<main hidden>'), (f"<p>{CALL}</p>", f"<nav>{CALL}</nav>"),
    ("<a href", '<a aria-disabled="true" href'), (PORTAL, "javascript:alert(1)"),
    (PORTAL, "https://other.smapply.org/prog/ocean_ure_applicants/"),
    (PORTAL, "https://ocean.smapply.org/prog/island_ure_applicants/"),
    (PORTAL, ROOT + "other/apply/"),
])
def test_conflicting_or_missing_evidence_rejects_recovery(before, after):
    assert not residential_research(_page(BODY.replace(before, after)))


@pytest.mark.parametrize("extra", [
    "Applications are closed.", "Students can participate remotely.", "This programme is hybrid.",
    "Other internships are also offered.", "Corporate internship.", "Tuition is USD 1500.",
    "Funding not guaranteed.", "A participation fee applies.", "Stipend subject to availability.",
    "Applications for the 2027 Island URE program are now open, and are due February 15th.",
    "Application closes March 1.", "Additional session August 15–25, 2027.",
    "<header>URE applications are closed.</header>", "Admission to a doctoral program.",
    '<a href="https://other.example.org/apply/">Apply here</a>',
])
def test_beyond_main_is_checked_for_alternative_calls_and_conflicts(extra):
    assert not residential_research(_page(BODY + extra))


def test_unregistered_or_stale_placement_cannot_confirm_cohort():
    page = _page()
    assert not residential_research(replace(page, stale_if_error=True))
    for change in ({"follow_links": True}, {"layer": "discovery"}, {"name": "Ocean Company Internships"}):
        assert not residential_research(replace(page, source=replace(page.source, **change)))
