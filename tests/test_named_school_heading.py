"""A terse official page can place the real title directly above teaching dates."""
from dataclasses import replace
from datetime import date

import pytest
from bs4 import BeautifulSoup

from research_school_radar.extract import _extract_title, extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 26)
TITLE = "SAGI Summer School 2027"
DATES = "July 26 - August 6, 2027"
DETAIL = f"""<article>
    <h2>Overview</h2>
    <div><h3>{TITLE}</h3><p>{DATES} at ICISE, Quy Nhon, Vietnam</p></div>
    <p>The {TITLE} (3S27) invites applications from undergraduate and graduate students in astronomy.</p>
</article>"""


def school(markup=DETAIL):
    url = "https://school.example.edu/2027/3S27/"
    source = Source("Institute", url, "1", "Southeast Asia", "summer_school", programme_key="test-training")
    html = f"<html><body><p>Venue ICISE, Quy Nhon, Vietnam. Registration Deadline: Feb 28th, 2027.</p>{markup}</body></html>"
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(url, "3S27", text, html, source, DAY)


def test_named_subheading_recovers_a_dated_school_without_inventing_support():
    with evaluation_date(DAY):
        row = extract_candidate(school(), {})
        assert row.title == TITLE
        assert (row.start_date, row.end_date) == (date(2027, 7, 26), date(2027, 8, 6))
        assert row.deadline == date(2027, 2, 28)
        assert row.fee_eur is None and row.funding_available is None
        assert public_tier(apply_hard_filters(row, {})) == "unresolved"


@pytest.mark.parametrize("body", [
    DETAIL.replace(TITLE, "Summer School 2027"),
    DETAIL.replace(TITLE, "SAGI Summer School 2026"),
    DETAIL.replace(TITLE, "SAGI Summer School"),
    DETAIL.replace("invites applications", "published photos"),
    DETAIL.replace("<h3>", "<h3 hidden>"),
    DETAIL.replace("<div>", '<div aria-hidden="true">'),
    DETAIL.replace("<div>", '<div style="display: none">'),
    DETAIL.replace("<div>", "<aside>").replace("</div>", "</aside>"),
    DETAIL.replace("<h3>", '<h3><a href="/other">').replace("</h3>", "</a></h3>"),
    DETAIL.replace("<p>July", "<p>Registration period July"),
    DETAIL + "<article><h3>Other Winter School 2027</h3></article>",
    DETAIL + "<p>Course dates: July 7 - July 10, 2027</p>",
    DETAIL + "<p>Application deadline: February 20, 2027</p>",
])
def test_subheading_cannot_authorize_ambiguous_or_unattributed_calls(body):
    assert not _extract_title(school(body))


def test_only_a_fresh_registered_school_can_use_the_fallback():
    page = school()
    assert not _extract_title(replace(page, stale_if_error=True))
    assert not _extract_title(replace(page, html=page.html.replace("<p>Venue", "<p hidden>Venue")))
    assert not _extract_title(replace(page, text=page.text.replace("Feb 28th", "Oct 28th")))
    for changes in ({"programme_key": ""}, {"layer": "discovery"}, {"source_type": "directory"}):
        assert not _extract_title(replace(page, source=replace(page.source, **changes)))
    assert _extract_title(replace(page, title="The Observatory School")) == "The Observatory School"
