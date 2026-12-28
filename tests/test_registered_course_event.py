"""Course dates and the participant form must describe one visible academic call."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.registered_call import labelled_call
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml


ROOT = "https://river.example.edu/events/42"
TITLE = "Research Methods Course for Research Scholars in History"
FORM = "https://forms.gle/Examples1234"
DAY = date(2026, 12, 29)
PROFILE = load_yaml(Path("config/profile.yaml"))
PERIOD = "15th to 24th February, 2027"
SUMMARY = "The aim of the course is to improve research design and oral history methods."
DETAILS = f"""<p>Call for Applications</p><p>River University invites applications from
doctoral students in history to participate in <strong>Ten Days {TITLE}</strong></p>
<p>Sponsored by the Research Council</p><p>Course will be offered {PERIOD}</p>
<p>{SUMMARY} Submit the application form: <a href="{FORM}">{FORM}</a> by January 14, 2027.</p>"""


def _markup(format_="table", details=DETAILS):
    fields = [
        ("Event From Date", '<time datetime="2027-02-15T12:00:00Z">15/02/2027</time>'),
        ("Event End Date", '<time datetime="2027-02-24">24/02/2027</time>'),
        ("Event Title", TITLE),
        ("Event Details", details),
    ]
    rows = {
        "table": "<tr><th>{}</th><td>{}</td></tr>",
        "dl": "<dt>{}</dt><dd>{}</dd>",
        "div": '<div><div class="field__label">{}</div><div class="field__item">{}</div></div>',
    }
    content = "".join(rows[format_].format(label, value) for label, value in fields)
    return f"<h1>{TITLE}</h1><article><{format_}>{content}</{format_}></article>"


def _page(html):
    title = TITLE + " | River University, River City"
    source = Source("River University Research Methods Course", ROOT, "1", "South Asia",
                    "research_training_provider", programme_key="course", health_id="course", follow_links=False)
    html = f'<title>{title}</title><nav>Online catalogue</nav>{html}'
    return Page(ROOT, title, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, source, DAY)


@pytest.mark.parametrize("format_", ["table", "dl", "div"])
def test_corroborated_event_becomes_reviewable_without_inventing_attendance_or_a_grant(format_):
    page = _page(_markup(format_))
    with evaluation_date(DAY):
        row, = extract_with_programme_evidence([page], PROFILE)
        row = apply_hard_filters(row, PROFILE)
        assert row.title == TITLE and row.organizer == "River University"
        assert row.eligibility == "doctoral students in history" and row.summary == SUMMARY
        assert (row.start_date, row.end_date, row.duration_days) == (date(2027, 2, 15), date(2027, 2, 24), 10)
        assert row.deadline == date(2027, 1, 14) and row.application_link == FORM
        assert row.deadline_status == "open" and row.duration_evidence == PERIOD
        assert FORM + " by January 14, 2027" in row.deadline_evidence
        for field in ("deadline_evidence", "duration_evidence"):
            assert getattr(row, field) in page.text and row.evidence_sources[field] == ROOT
        assert row.mode == "uncertain" and not row.location and not row.mode_evidence
        assert row.funding_available is None and not row.funding_evidence and row.fee_eur is None
        assert not public_tier(row) and row.failed_hard_conditions == ["in-person status is uncertain"]


def test_only_independent_teaching_venue_evidence_permits_the_ordinary_directory():
    place = "Course Location The Course will be held at River University in River City."
    html = _markup(details=DETAILS.replace(FORM, ROOT + "/apply") + f"<p>{place}</p>")
    with evaluation_date(DAY):
        row, = extract_with_programme_evidence([_page(html)], PROFILE)
        row = apply_hard_filters(row, PROFILE)
        assert row.mode == "in-person" and row.mode_evidence == place
        assert row.application_link == ROOT + "/apply" and public_tier(row) == "unresolved"
    with evaluation_date(date(2027, 1, 15)):
        row, = extract_with_programme_evidence([_page(html)], PROFILE)
        assert not public_tier(apply_hard_filters(row, PROFILE)) and row.deadline_status == "closed"


@pytest.mark.parametrize(("old", "new"), [
    ("2027-02-15T", "2027-02-16T"), ("24/02/2027", "23/02/2027"), ("2027-02-24", "2027-02-25"),
    ("15th to 24th", "16th to 24th"), ("Ten Days", "Five Days"),
    ("Event End Date", "Event From Date"), ("Event From Date", "Application Start Date"),
    ("<time", "<time hidden"), ("<h1>", "<h1 hidden>"),
    ("Event Title</th><td>" + TITLE, "Event Title</th><td>Another course"),
    ("River University invites", "Other University invites"),
    ("doctoral students", "job applicants"), ("Call for Applications", "Previous courses"),
    ("January 14, 2027", "January 14"), ("January 14, 2027", "February 16, 2027"),
    ("January 14, 2027", "January 14, 2025"), (" by January", "</p><p> by January"),
    ("Submit the", "Do not submit the"), ("application form", "travel application form"),
    ("<a href", '<a aria-disabled="true" href'), ("<a href", "<a hidden href"),
    (FORM, "javascript:alert(1)"), (FORM, "https://forms.gle.example.org/Examples1234"),
    (FORM, "https://other.example.edu/apply"), (f'href="{FORM}"', 'href="https://forms.gle/OtherForm"'),
])
def test_changed_or_ambiguous_fields_do_not_confirm_an_event(old, new):
    assert not labelled_call(_page(_markup().replace(old, new)))


@pytest.mark.parametrize("extra", [
    "Applications are now closed.", "Online only.", "Participant fee is $1,500.",
    "Applications deadline: February 1, 2027.", "Register by January 20, 2027.",
    '<a href="https://forms.gle/AnotherForm">Other students</a>',
    "Course runs March 10–20, 2027.", "A second call for applications is available.",
])
def test_conflicts_outside_the_event_panel_veto_the_call(extra):
    assert not labelled_call(_page(_markup() + extra))


def test_one_registered_root_and_one_event_required():
    page = _page(_markup())
    assert not labelled_call(_page(_markup() * 2))
    assert not labelled_call(replace(page, stale_if_error=True))
    assert not labelled_call(replace(page, url=ROOT + "/other"))
    for change in ({"layer": "discovery"}, {"follow_links": True}, {"evidence_urls": {"fees": ROOT + "/cost"}}):
        assert not labelled_call(replace(page, source=replace(page.source, **change)))
