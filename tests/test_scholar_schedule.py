"""A research placement ending at a symposium remains one programme."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.scholar_schedule import scholar_schedule
from research_school_radar.utils import clean_space, load_yaml


DAY = date(2026, 12, 28)
PROFILE = load_yaml(Path("config/profile.yaml"))
URL = "https://www.example.edu/scholars/"
TITLE = "Alpine Scholars Program"
TIMELINE = """<h2>Key Application Steps</h2><ol>
<li>Opening of the application site: November 1st, 2026</li>
<li>Deadline for applications: February 1st, 2027</li>
<li>Notification of the results to applicants: April 2027</li>
<li>Alpine Scholars Program at the Research Institute: July 1 to September 3, 2027</li>
<li>Annual Symposium at Hilltown: September 1 to September 3, 2027</li></ol>"""
OFFER = """<h1>Alpine Scholars Program</h1>The Alpine Scholars Program at Research Institute will provide
students from European universities the opportunity to work on supervised research projects during
an eight-week summer internship in Research Institute.
Applicants to the ASP must 1) be undergraduate students who: are enrolled in a university in Europe
and have studied there for at least a year. Applicants must be able to attend the full program,
including the symposium in Hilltown, to be held in September 2027.
""" + TIMELINE + """
Online application <a href="http://applications.example.edu/form">application portal</a>
opening on November 1, 2026 and closing on February 1, 2027.
<h2>Financial support and benefits</h2>Accommodation
Scholars will be housed in private rooms in Paris (University Residence) near the campus.
<button id="toggle" aria-controls="details" aria-expanded="false">Financial support</button>
<div id="details" hidden role="region" aria-labelledby="toggle">
Scholars will receive a total stipend of € 1300 to cover living expenses.</div>
Travel costs Non-local Scholars may claim up to € 300 as travel expenses for their travel to Paris.
To receive the reimbursement of travel expenses, students will need to provide original receipts and validated boarding passes.
Health Insurance Expectations Undertake an 8 weeks intensive research project in one of the participating laboratories.
Frequently Asked Questions In 2026 the programme ended on September 4th."""
ASSIGNMENT = """<h1>Apply</h1>
The application period for the University Alpine Scholars Programme 2027 is now open!
The application period will end February 1st, 2027 at 12:00 noon CET.
<a href="https://apply.example.edu/form">Online application form</a>
<h2>Important dates</h2><table>
<tr><td>Application start:</td><td>November 1<sup>st</sup>, 2026</td></tr>
<tr><td>Deadline for applications and recommendations:</td><td>February 1<sup>st</sup>, 2027</td></tr>
<tr><td>Earliest offers:</td><td>March 1st, 2027</td></tr>
<tr><td>Final results:</td><td>by early April 2027</td></tr>
<tr><td>Programme start:</td><td>July 2<sup>nd</sup>, 2027</td></tr>
<tr><td>Programme end:</td><td>September 4<sup>th</sup>, 2027</td></tr>
<tr><td>Alpine Scholars EU Hilltown Symposium:</td><td>September 1<sup>st</sup> - 4<sup>th</sup>, 2027</td></tr>
</table>The laboratories will be announcing their availability for the 2026 summer.
At some point in your application, you will be asked to give a choice of two preferred projects .
This will help the evaluation team to coordinate optimal lab placements.
Alpine Scholars Europe Programme applicants must be undergraduate students:
enrolled full-time in Europe and passionate about research. English (B2 minimum) is required for participation
in the programme. Deadline for applications (including reference letters): 1st February 2027 at 12:00 noon CET."""


def _page(body=OFFER, host="Research Institute"):
    title = TITLE + " | " + host
    source = Source(host + " " + TITLE, URL, "1", "continental Europe", "research_training_provider",
                    programme_key="alpine", health_id="alpine", follow_links=False)
    html = f"<title>{title}</title>{body}"
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(URL, title, text, html, source, DAY)


def _record(page, day=DAY):
    with evaluation_date(day):
        row, = extract_with_programme_evidence([page], PROFILE)
        row = apply_hard_filters(row, PROFILE)
        assert row.identity_key == "alpine:2027" and row.type == "summer_research_programme"
        assert not row.sessions and row.duration_days == 65 and row.deadline == date(2027, 2, 1)
        for field in ("deadline_evidence", "opening_evidence", "duration_evidence", "eligibility", "summary",
                      "mode_evidence", "funding_evidence", "funding_scope"):
            assert getattr(row, field) in page.text
        return row, public_tier(row)


def test_whole_period_includes_the_required_final_meeting_without_doubling_the_days():
    page = _page()
    row, tier = _record(page)
    assert (row.start_date, row.end_date) == (date(2027, 7, 1), date(2027, 9, 3))
    assert "Symposium at Hilltown" in row.duration_evidence and "attend the full program" in row.eligibility
    assert row.location == "Paris" and row.organizer == "Research Institute"
    assert row.funding_available and "€ 1300" in row.funding_evidence and "up to € 300" in row.funding_scope
    assert not row.fee and row.fee_eur is None and not row.fee_evidence
    assert row.application_link == URL and row.deadline_status == "open" and tier == "funded"
    assert _record(page, date(2026, 10, 31))[0].deadline_status == "not_open"
    assert _record(page, date(2027, 2, 2))[0].deadline_status == "closed"


def test_audit_keeps_last_attendance_requirement_and_separate_expense_scope_within_budget():
    from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet

    page = _page()
    row, _ = _record(page)
    limit = max(200, len(row.eligibility) - 55)
    assert limit < len(row.eligibility)
    config = RecordAuditConfig(max_chars_per_snippet=limit)
    packet = build_evidence_packet(row, [page], [], config)
    parts = [s["text"] for s in packet if s["kind"] == "eligibility_extract"]
    assert " ".join(parts) == row.eligibility and len(parts) == 2
    assert all(s["source_url"] == URL and len(s["text"]) <= limit for s in packet)
    assert len(packet) <= config.max_evidence_snippets
    assert sum(len(s["text"]) for s in packet) <= config.max_total_evidence_chars
    assert any(s["kind"] == "funding_scope" and "up to € 300" in s["text"] for s in packet)
    for pages in ([], [replace(page, text="Another programme")], [replace(page, stale_if_error=True)]):
        packet = build_evidence_packet(row, pages, [], config)
        assert len([s for s in packet if s["kind"] == "eligibility_extract"]) == 1


def test_old_lab_availability_cannot_establish_the_new_host_or_support():
    row, tier = _record(_page(ASSIGNMENT, "Sample University"))
    assert (row.start_date, row.end_date) == (date(2027, 7, 2), date(2027, 9, 4))
    assert "September 1 st - 4 th , 2027" in row.duration_evidence
    assert row.mode == "uncertain" and not row.location and row.funding_available is None
    assert row.source_conflicts and not tier and row.failed_hard_conditions


@pytest.mark.parametrize(("old", "new"), [
    ("1 to September 3", "1 to September 4"),
    ("September 1 to", "July 1 to"),
    ("Notification of the results to applicants: April 2027", "Notification of the results to applicants: April 2026"),
    ("April 2027", "October 2027"),
    ("an 8 weeks", "a 6 weeks"),
    ("July 1 to", "August 1 to"),
    ("The Alpine Scholars", "The Other Scholars"),
    ("to be held in September 2027", "to be held in September 2026"),
    ("to be held in September 2027", "to be held in August 2027"),
    ("closing on February 1", "closing on February 2"),
    ("opening on November 1", "opening on November 12"),
    ("Annual Symposium", "Parallel course"),
    ("at the Research Institute:", "at the Other Institute:"),
    ("at Hilltown:", "at Different City:"),
    ("work on supervised research projects", "participate in activities"),
    ("http://applications.example.edu/form", "http://example.edu.other.org/form"),
    ("http://applications.example.edu/form", "javascript:void(0)"),
    ('aria-controls="details"', 'aria-controls="wrong-target"'),
    ("will receive a total", "may receive a total"),
    ("Financial support and benefits", "Previous edition"),
    ("€ 1300", "€ 0"),
])
def test_inconsistent_or_incomplete_calls_are_rejected(old, new):
    assert old in OFFER
    assert scholar_schedule(_page(OFFER.replace(old, new, 1))) is None


@pytest.mark.parametrize("extra", [
    "This programme has been cancelled.", "Virtual course.", "Applications are now closed.",
    "Some places are filled.", "A €500 registration fee applies.", "Mandatory tuition applies.",
    "Additional costs: USD 400.", "There is an additional payment.", "The stipend is not guaranteed.",
    "The stipend is only for selected interns.", "Housing is subject to selection.", "Funding is competitive.",
    "Application deadline: January 20, 2027.", "Programme dates July 12 to July 31, 2027.",
    "<h2>Important dates</h2>", TIMELINE,
])
def test_conflicting_text_outside_the_main_block_prevents_confirmation(extra):
    assert scholar_schedule(_page(OFFER + extra)) is None


@pytest.mark.parametrize(("old", "new"), [
    ("1st February", "10th February"),
    ("end February 1st", "end March 1st"),
    ("2027 is now open", "2026 is now open"),
    ("September 4<sup>", "September 3<sup>"),
    ("Programme end:", "Registration ends:"),
    ("optimal lab placements", "selected activities"),
])
def test_alternate_table_needs_cross_checked_cutoffs_and_supervision(old, new):
    assert old in ASSIGNMENT
    assert scholar_schedule(_page(ASSIGNMENT.replace(old, new), "Sample University")) is None


def test_bounded_to_one_fresh_registered_programme():
    p = _page()
    for page in (replace(p, stale_if_error=True), replace(p, url=URL + "other"),
                 replace(p, source=replace(p.source, follow_links=True)),
                 replace(p, source=replace(p.source, layer="discovery")),
                 replace(p, source=replace(p.source, evidence_urls={"application": URL + "apply"}))):
        assert scholar_schedule(page) is None
