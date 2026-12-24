"""Cases from the independent call sample, with all dates pinned."""
from datetime import date

import pytest

from research_school_radar.date_extraction import _date_ranges, _all_deadlines
from research_school_radar.discovery_content import prepare_discovery_page
from research_school_radar.extract import extract_candidate
from research_school_radar.lead_recovery import recovery_links
from research_school_radar.models import Page, Source

DAY = date(2026, 12, 23)


def discovery(html):
    url = "https://school.example.edu/research"
    source = Source("Discovery: wrong search headline", url, "discovery", "global", "search_result")
    return prepare_discovery_page(Page(url, "", "", html, source, DAY))


@pytest.mark.parametrize("span, start, end", [
    ("will start on Monday July 5 and will end on Friday July 9, 2027", (7, 5), (7, 9)),
    ("June 04, 2027, through Friday, July 30, 2027", (6, 4), (7, 30)),
    ("07/06/2027 — 18/06/2027", (6, 7), (6, 18)),
])
def test_explicit_course_span_with_verbatim_evidence(span, start, end):
    assert _date_ranges("On-site program " + span) == [(date(2027, *start), date(2027, *end), span)]


@pytest.mark.parametrize("span", [
    "04/05/2027 — 07/05/2027", "05/26/2027 — 06/04/2027", "30/02/2027 — 10/03/2027",
    "Hotel booking dates 14/07/2027 — 18/07/2027",
    "Online Application Period November 1, 2026 - February 1, 2027",
    "Applications will start on Monday July 5 and will end on Friday July 9, 2027",
    "Registration period: June 04, 2027, through Friday, July 30, 2027",
])
def test_application_and_ambiguous_windows_do_not_describe_teaching(span):
    assert not _date_ranges(span)


def test_deadline_heading_is_not_a_deadline_at_the_opening_date():
    dates = "Important Dates and Deadlines Application Opens: November 2, 2026 Application Deadline: January 10, 2027"
    assert _all_deadlines(dates) == [(date(2027, 1, 10), "Application Deadline: January 10, 2027")]


def test_call_heading_does_not_mask_the_teaching_dates():
    text = "Climate Summer School call for applications 7-11 June 2027 in Paris."
    assert _date_ranges(text) == [(date(2027, 6, 7), date(2027, 6, 11), "7-11 June 2027")]
    assert not _date_ranges(text, application_window=True)


def test_opening_day_is_resolved_only_for_a_single_explicit_window():
    page = discovery("""<main><h1>Climate Summer School 2027</h1>
        <p>Course dates: 21 June – 2 July 2027. In person.</p>
        <p>Applications are now open until 21 January 2027.</p>
        <p>Application form Applications will open on 30 November 2026.</p></main>""")
    before = extract_candidate(page, {}, as_of=date(2026, 11, 29))
    assert before.deadline_status == "not_open"
    assert before.application_opens == date(2026, 11, 30)
    assert before.opening_evidence == "Applications will open on 30 November 2026"
    assert before.deadline == date(2027, 1, 21)
    assert extract_candidate(page, {}, as_of=DAY).deadline_status == "open"
    assert extract_candidate(page, {}, as_of=date(2027, 1, 22)).deadline_status == "closed"
    page.text += " Applications are not yet open."
    held = extract_candidate(page, {}, as_of=DAY)
    assert held.deadline_status == "not_open" and not held.application_opens


def test_conflicting_opening_dates_never_trigger_automatic_reopening():
    page = discovery("""<h1>Climate Summer School 2027</h1>
        <p>Course dates: 21 June – 2 July 2027. Application deadline 21 January 2027.</p>
        <p>Applications will open on 30 November 2026. Applications will open on 9 January 2027.</p>""")
    held = extract_candidate(page, {}, as_of=DAY)
    assert held.deadline_status == "not_open" and not held.application_opens


def test_one_research_call_per_panel_without_sibling_fields_or_links():
    html = """<main><h1>Undergraduate Research</h1>
    <div class="accordion"><h3>Summer Research Program [Application Open]</h3>
      <p>University of Science. 9 weeks, join a research group on site.
      Application deadline: January 10, 2027. Dates: June 21 – August 20, 2027.</p>
      <a href="/summer/">Application</a></div>
    <div class="accordion"><h3>Regular Lab Program</h3><p>Application deadline: August 20, 2027.
      All participants receive a stipend.</p><a href="/other">Apply now</a></div></main>"""
    page = discovery(html)
    candidate = extract_candidate(page, {}, as_of=DAY)
    assert candidate and candidate.deadline == date(2027, 1, 10)
    assert candidate.title == "Summer Research Program"
    assert "stipend" not in page.text and "/other" not in page.html
    assert "/summer/" in page.html
    conflicting = discovery(html.replace("Regular Lab Program", "Another Summer Research Program"))
    assert not extract_candidate(conflicting, {}, as_of=DAY)


def test_cookie_dialog_cannot_replace_the_visible_school_or_block_follow_up():
    landing = discovery("""<title>Summer School</title><main>River Institute Summer School welcomes applications.
        <a href="/how-to-apply/">How to Apply</a></main><aside><h2>Cookies</h2></aside>""")
    assert recovery_links(landing) == ["https://school.example.edu/how-to-apply/"]
