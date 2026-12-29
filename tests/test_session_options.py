"""Separate site choices and tuition schedules must not collapse to a single offer."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import (
    approved_scanner_records, is_archive_candidate, is_display_candidate, is_upcoming_candidate, public_tier,
)
from research_school_radar.registered_call import labelled_call
from research_school_radar.report import render_report
from research_school_radar.run_date import evaluation_date
from research_school_radar.session_options import fellowship_sessions
from research_school_radar.site_feed import render_feed
from research_school_radar.utils import clean_space, load_yaml

TODAY = date(2026, 12, 20)
PROFILE = load_yaml(Path("config/profile.yaml"))
FELLOW = """
<h1>Summer Undergraduate Research Fellowship (LABS)</h1>
<h2>2027 LABS Vacancy Announcements are open!</h2>
<p>Apply to <a href="https://example.edu/east">LABS East</a>
or <a href="https://example.edu/west">LABS West</a></p>
<p>Due dates:</p>
<ul><li>Student applications must be submitted by 11:59 pm ET on Tues, Jan 26, 2027.</li>
<li>Letters of Recommendation must be submitted by 11:59 pm ET on Fri, Jan 29, 2027.</li></ul>
<h2>2027 LABS Program Dates</h2>
<ul><li>Main 11-week program: June 2 - Aug 13</li>
<li>9-week program: June 14 - Aug 13</li>
<li>Offset 11-week program: June 14 - Aug 27</li></ul>
<p>Spend your summer here for 11 weeks of hands-on lab experience with university mentors in one of our labs.</p>
<p>In 2026, we offered a $6,000 summer stipend and housing.</p>
<h2>Eligibility and Requirements</h2>
<p>You must be an undergraduate student enrolled full-time at an accredited college.</p>
<h2>How to Apply</h2>
"""
FIELD = """
<h2>2027 Field Season: May 30 - July 3</h2>
<p>The Ridge Project is seeking qualified applicants for its next season of fieldwork at the site of Ridge in Italy.
Field school students will receive instruction in measuring and surveying techniques.
Participants may attend for 2, 3, or 5 week sessions (May 30 - July 3):
S ession dates: May 30 - June 13, June 13 - July 3, May 30 - July 3.
Tuition is $2800 for 5 weeks, $1800 for 3 weeks, or $1200 for 2 weeks and includes weekday board.
The deadline for applications is May 1, 2027.
Apply for external scholarships.</p><a href="/application">Application</a>
"""


def _page(html, field):
    title = "Ridge Project - Home" if field else "Summer Undergraduate Research Fellowship (LABS) | Example"
    name = "Ridge Project Field School" if field else "Example Summer Undergraduate Research Fellowship"
    source = Source(name, "https://example.edu/summer", "1", "Europe", "research_training_provider",
                    programme_key="research", health_id="research", follow_links=False)
    return Page(source.url, title, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, source, TODAY)


def _record(html, field):
    page = _page(html, field)
    with evaluation_date(TODAY):
        row, = extract_with_programme_evidence([page], PROFILE)
        row = candidate_from_mapping(candidate_to_dict(row))
        assert row.source_conflicts and not public_tier(apply_hard_filters(row, PROFILE))
        advisory = replace(row, fee_eur=0, mode="in-person", failed_hard_conditions=[],
                           failed_recommendation_conditions=[], duration_days=20)
        assert not is_display_candidate(advisory)
        assert not is_archive_candidate(replace(advisory, deadline_status="closed"))
        assert not is_upcoming_candidate(replace(advisory, deadline_status="not_open",
                                                 opening_evidence="Apply", application_opens=date(2027, 1, 1)))
        assert not approved_scanner_records([row], [advisory])
        assert advisory.title not in render_report([advisory], [])
        assert "<item>" not in render_feed([advisory], duration=str, public_location=str, topics_label=str)
        assert row.funding_available is None and not row.funding_evidence and row.fee_eur is None
        for quote in (row.duration_evidence, row.deadline_evidence, row.summary):
            assert quote and quote in page.text
        return row


def test_field_school_prices_adhere_to_their_duration_even_when_tuition_order_differs():
    row = _record(FIELD, True)
    assert row.deadline == date(2027, 5, 1) and row.duration_days == 35
    assert [s.name for s in row.sessions] == ["2 weeks · $1200", "3 weeks · $1800", "5 weeks · $2800"]
    assert [s.duration_days for s in row.sessions] == [15, 21, 35]
    assert row.fee in row.fee_evidence and "weekday board" in row.fee_evidence
    assert row.application_link == "https://example.edu/application"


def test_fellowship_keeps_offset_and_main_tracks_and_does_not_apply_last_year_stipend():
    row = _record(FELLOW, False)
    assert row.deadline == date(2027, 1, 26) and "Jan 29" not in row.deadline_evidence
    assert row.start_date == date(2027, 6, 2) and row.end_date == date(2027, 8, 27)
    assert [s.duration_days for s in row.sessions] == [73, 61, 75]
    assert row.duration_days == 75 and row.mode == "uncertain" and not row.location
    assert row.application_link == row.source_url and not row.fee


@pytest.mark.parametrize("old,new", [
    ("2027 Field Season", "2026 Field Season"), ("2027 Field Season", "Exhibition Dates"),
    ("3, or 5", "4, or 5"), ("May 30 - June 13", "May 31 - June 21"),
    ("June 13 - July 3", "June 13 - July 4"), ("S ession dates", "Event dates"),
    ("for 2 weeks", "for 3 weeks"), ("for 2 weeks", "for early applicants"),
    ("weekday board.", "weekday board. There is a $300 deposit."),
    ("<h2>", "<h2>2026 Field Season: June 5 - July 4</h2><h2>"),
    ("S ession dates", "Additional session July 1 - July 8. Session dates"),
    ("May 1, 2027", "June 1, 2027"), ("May 1, 2027", "May 1, 2026"),
    ('href="/application"', 'href="https://third.example/apply"'),
])
def test_unbound_field_sessions_and_charges_are_not_mixed(old, new):
    assert old in FIELD
    assert not labelled_call(_page(FIELD.replace(old, new), True)).get("sessions")


@pytest.mark.parametrize("old,new", [
    ("2027 LABS Program Dates", "2026 LABS Program Dates"), ("Jan 26", "Jan 27"),
    ("Student applications", "Housing applications"), ("Jan 29", "Jan 33"),
    ("9-week program", "8-week program"), ("Aug 13", "Aug 14"),
    ("June 2 - Aug 13", "June 4 - Aug 13"),
    ("</ul>", "</ul>Alternate session June 3 - Aug 7"),
    ("Offset 11-week", "Main 11-week"), ("open!", "closed!"),
    ("example.edu/west", "example.edu/east"), ("hands-on", "potential"),
])
def test_inconsistent_fellowship_calendar_cannot_be_rescued(old, new):
    assert old in FELLOW
    assert not fellowship_sessions(_page(FELLOW.replace(old, new), False))


@pytest.mark.parametrize("html,field", [(FIELD, True), (FELLOW, False)])
def test_only_fresh_registered_single_page_can_supply_an_edition_year(html, field):
    page = _page(html, field)
    for changed in (replace(page, stale_if_error=True), replace(page, url=page.url + "/past"),
                    replace(page, source=replace(page.source, layer="discovery"))):
        assert not (labelled_call(changed).get("sessions") if field else fellowship_sessions(changed))
