"""The public calendar and controlled student sections must describe one intake."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.disclosed_intake import disclosed_intake
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml


DAY = date(2026, 12, 28)
PROFILE = load_yaml(Path("config/profile.yaml"))
URL = "https://science.example.edu/scholars/"
NAME = "UCity Science Scholars Program"
TITLE = NAME + " | University of City"
CALENDAR = f"""<title>{TITLE}</title><h1>{NAME}</h1><table>
<tr><th>Key Dates for 2027 Program</th></tr>
<tr><th>Online Application Period</th><td>November 1, 2026 - February 1, 2027 3 p.m. JST</td></tr>
<tr><th>Program Period</th><td>June 3 - August 5, 2027</td></tr></table>"""
OVERVIEW = f"""The objective of the program is to provide undergraduate students with eight weeks of
biomedical research experience in the laboratory. In addition to working full time in the laboratory for 8 weeks,
the program features Online Japanese language classes. Full participation throughout the specified period is mandatory.
{NAME} 2027 June 3 - July 30, 2027 Check-out July 31, 2027
Science Scholars Asia Symposium 2027 at West University August 3 - 5, 2027
Financial Support Accommodation : Accommodation at an off-campus residence near campus will be provided
for the duration of the program. Some labs may require commuting by train.
The program will provide round-trip airfare to City for international students.
A stipend of JPY 230,000 will be provided and may be used at your discretion for meals.
Allow for travel to the residence in City. All participants must arrange their own private health and travel insurance."""
AUDIENCE = f"""{NAME} applicants must be undergraduate students who:
Study at universities in Asia, have completed their first year and will resume undergraduate studies
for one term after the program ends. If your current degree program is not taught in English, provide a language certificate.
Full participation includes required meetings and the Science Scholars Asia Symposium.
Reside in the accommodation provided by UCity; and Participate fully in the day-to-day life of the research group,
including laboratory meetings."""
PROJECTS = "Applicants may select only one project. Host Professor Research Topic"
CALL = "Application Deadline 3 p.m. on February 1, 2027 (JST)"


def _panel(title, text):
    return (f'<div class="acdHead"><h2>{title}</h2><div class="acdOpen">Expand</div></div>'
            f'<div class="acdPanel" style="display:none;"><p>{text}</p></div>')


BODY = (CALENDAR + _panel("1. Program Overview", OVERVIEW) + _panel("2. Eligibility & Expectations", AUDIENCE)
        + _panel("3. Projects", PROJECTS) + _panel("4. Application", CALL))


def _page(html=BODY):
    source = Source(NAME, URL, "1", "East Asia", "research_training_provider",
                    health_id="example-scholars", programme_key="example-scholars", follow_links=False)
    return Page(URL, TITLE, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, source, DAY)


def test_required_lab_and_symposium_are_one_continuous_intake():
    page = _page(BODY + "<p>The program office will be closed on January 4, 2027.</p>")
    with evaluation_date(DAY):
        skips = {}
        row, = extract_with_programme_evidence([page], PROFILE, skips)
        assert not skips and row.identity_key == "example-scholars:2027"
        assert row.type == "summer_research_programme" and row.organizer == "University of City"
        assert row.application_opens == date(2026, 11, 1) and row.deadline == date(2027, 2, 1)
        assert row.deadline_status == "open" and row.deadline_evidence == CALL and row.application_link == URL
        assert row.location == "City" and row.mode == "in-person" and "Asia" in row.eligibility
        assert row.start_date == date(2027, 6, 3) and row.end_date == date(2027, 8, 5)
        assert row.duration_days == 64 and not row.sessions
        assert "JPY 230,000" in row.funding_evidence and "insurance" in row.funding_scope
        assert row.fee_eur is None and row.funding_available
        for field in ("opening_evidence", "deadline_evidence", "duration_evidence", "mode_evidence",
                      "eligibility", "funding_evidence", "funding_scope"):
            assert getattr(row, field) in page.text and row.evidence_sources[field] == URL
        assert public_tier(apply_hard_filters(row, PROFILE))


@pytest.mark.parametrize(("day", "status"), [(date(2026, 10, 31), "not_open"), (date(2027, 2, 2), "closed")])
def test_dates_rechecked_without_new_fetch(day, status):
    with evaluation_date(day):
        row, = extract_with_programme_evidence([_page()], PROFILE)
        assert row.deadline_status == status and not public_tier(apply_hard_filters(row, PROFILE))


@pytest.mark.parametrize(("old", "new"), [
    ("Expand", "Archived"),
    ("4. Application", "4. Previous application"),
    ('class="acdOpen"', 'class="acdOpen" hidden'),
    ('class="acdPanel"', 'class="acdPanel" aria-hidden="true"'),
    ('style="display:none;"', 'style="display:none;visibility:hidden"'),
    (CALL, f"<del>{CALL}</del>"),
    ("Key Dates for 2027", "Key Dates for 2026"),
    ("3 p.m. JST", "5 p.m. JST"),
    ("February 1, 2027 (JST)", "February 2, 2027 (JST)"),
    ("June 3 - July", "June 4 - July"),
    ("July 30", "July 1"),
    ("August 3 - 5", "August 3 - 6"),
    ("August 3 - 5", "July 29 - August 5"),
    ("8 weeks", "4 weeks"),
    ("required meetings", "optional meetings"),
    ("Full participation", "Partial participation"),
    ("Host Professor", "Internship employer"),
    ("research group", "company"),
    ("will resume undergraduate studies", "will apply for a degree program"),
    ("the residence in City.", "the residence in City. Another option is the residence in Town."),
    ("will be provided", "might be provided"),
    ("will provide round-trip", "will not provide round-trip"),
    ("A stipend", "Only for selected applicants: A stipend"),
    ("3. Projects", "3. Previously archived projects"),
])
def test_no_repair_for_ambiguous_or_withdrawn_evidence(old, new):
    assert old in BODY
    page = _page(BODY.replace(old, new, 1))
    assert disclosed_intake(page) is None
    with evaluation_date(DAY):
        assert not extract_with_programme_evidence([page], PROFILE)


@pytest.mark.parametrize("extra", [
    "Applications have now closed.", "This course is fully online.", "Registration fee: 200 USD.",
    "Tuition costs €200.", "A second period June 5 - July 15, 2027.", "Apply for our degree program.",
    "Application deadline: 15 February 2027.", "No funding will be provided.",
    "Application deadline for applicants is 2 p.m. on February 1, 2027 (JST).",
    "Online Application Period November 1, 2026 - February 2, 2027 3 p.m. JST",
    "Support is limited to two participants.", "Students must pay for accommodation.",
    "Funding is subject to availability.", "The symposium is not mandatory.",
    _panel("5. Projects", PROJECTS), _panel("6. Application", CALL),
])
def test_contradictions_outside_sections_also_block_recovery(extra):
    assert disclosed_intake(_page(BODY + extra)) is None


def test_only_the_registered_root_can_use_controls():
    page = _page()
    for other in (replace(page, stale_if_error=True), replace(page, url=URL + "archive"),
                  replace(page, source=replace(page.source, follow_links=True)),
                  replace(page, source=replace(page.source, layer="discovery"))):
        assert disclosed_intake(other) is None
