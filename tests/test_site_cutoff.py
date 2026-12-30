from dataclasses import replace
from datetime import date
from urllib.parse import parse_qs, unquote, urlsplit

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.models import ProgrammeSession
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_components import candidate_deadline_cell
from research_school_radar.site_cutoff import application_cutoff
from research_school_radar.site_detail import render_opportunity_detail
from research_school_radar.site_public_api import _public_record
from research_school_radar.site_search_checks import GuideChecks
from research_school_radar.site_seo import SITE_URL


@pytest.fixture(autouse=True)
def fixed_today():
    with evaluation_date(date(2026, 12, 29)):
        yield


def call(quote, day=date(2027, 1, 4)):
    return replace(sample_candidate({}), deadline_status="open", deadline=day, deadline_evidence=quote,
                   source_url="https://training.example.edu/call", application_link="https://training.example.edu/apply",
                   start_date=date(2028, 1, 1), end_date=date(2028, 1, 10), sessions=[],
                   evidence_sources={}, evidence_excerpts={})


def test_official_noon_reaches_the_api_card_detail_and_calendar_clients():
    c = call("online application system will open on December 1, 2026 and will close at noon "
             "on January 4, 2027 (Japan Standard Time)")
    assert _public_record(c, None)["application_cutoff"] == {
        "utc": "2027-01-04T03:00:00Z", "official": "12:00 JST", "beijing": "2027-01-04 11:00",
    }
    for html in [candidate_deadline_cell(c), render_opportunity_detail(c)]:
        page = BeautifulSoup(html, "html.parser")
        clock = page.select_one('time.deadline-clock[datetime="2027-01-04T03:00:00Z"]')
        assert "12:00 JST" in clock.text and "北京时间 01-04 11:00" in clock.text
        google, outlook, ics = [a["href"] for a in page.select(".cal-menu a")[:3]]
        assert parse_qs(urlsplit(google).query)["dates"] == ["20270104T030000Z/20270104T030100Z"]
        query = parse_qs(urlsplit(outlook).query)
        assert query["startdt"] == ["2027-01-04T03:00:00Z"] and query["allday"] == ["false"]
        assert "DTSTART:20270104T030000Z\r\nDTEND:20270104T030100Z" in unquote(ics)


@pytest.mark.parametrize("quote,day,utc,beijing", [
    ("Applications must be submitted in the online system by 11 January 2027 at 2300hrs (CET)",
     date(2027, 1, 11), "2027-01-11T22:00:00Z", "2027-01-12 06:00"),
    ("Application Window Nov 1, 2026 - Feb 1, 2027 @ 11:59pm PT",
     date(2027, 2, 1), "2027-02-02T07:59:00Z", "2027-02-02 15:59"),
    ("The deadline to apply is Thursday, July 1, 2027 at 11:59 PM Mountain time.",
     date(2027, 7, 1), "2027-07-02T05:59:00Z", "2027-07-02 13:59"),
    ("Application Deadline 00:30 on January 1, 2027 (JST)",
     date(2027, 1, 1), "2026-12-31T15:30:00Z", "2026-12-31 23:30"),
    ("Applications are due by 8 a.m. (Central Time) Friday, Jan. 22, 2027.",
     date(2027, 1, 22), "2027-01-22T14:00:00Z", "2027-01-22 22:00"),
])
def test_conversion_preserves_official_day(quote, day, utc, beijing):
    clock = application_cutoff(call(quote, day))
    assert (clock["utc"], clock["beijing"]) == (utc, beijing)


@pytest.mark.parametrize("when", [
    "January 4, 2027, midnight CET", "January 4, 2027, 12:00 CST", "January 4 at noon JST",
    "January 4, 2027, 15:00", "January 5, 2027, 15:00 UTC", "Friday, January 4, 2027, 15:00 UTC",
    "January 4, 2027, 12:00 UTC for grants", "January 4, 2027 at 24:00 GMT", "01/04/2027 13:00 PT",
    "January 4, 2027, 12:00 CEST", "January 4, 2027, 13:00 pm UTC",
])
def test_uncertain_clocks_keep_all_day_event(when):
    c = call("Application deadline: " + when)
    assert "application_cutoff" not in _public_record(c, None)
    assert "DTSTART;VALUE=DATE:20270104" in unquote(candidate_deadline_cell(c))


def test_publication_detects_clock_drift_and_missing_evidence():
    c = call("Application deadline: January 4, 2027, 23:59 GMT")
    item = _public_record(c, None)
    path = item["language_urls"]["zh-Hans"].removeprefix(SITE_URL)
    page = BeautifulSoup(render_opportunity_detail(c), "html.parser")
    page.select_one(".deadline-clock .lang-en").decompose()
    check = GuideChecks()
    api = {"opportunities": [item], "deadline_refresh_date": "2026-12-29"}
    check.observe(path, page)
    error = f"application cutoff mismatch: {SITE_URL}{path}"
    assert error not in check.validate(api)
    page.select_one("#evidence-deadline blockquote").attrs.pop("cite")
    check.observe(path, page)
    assert error in check.validate(api)
    page.select_one("#evidence-deadline blockquote")["cite"] = c.source_url
    page.select_one(".deadline-clock")["datetime"] = "2027-01-04T00:00:00Z"
    check.observe(path, page)
    assert error in check.validate(api)


def test_no_borrowing_clocks_from_other_sources_or_sessions():
    c = call("Application deadline: January 4, 2027, 23:59 PT")
    session = ProgrammeSession("A", c.start_date, c.end_date, c.deadline)
    for change in [
        {"source_layer": "discovery", "discovery_verified": False}, {"deadline_status": "closed"},
        {"sessions": [session]}, {"evidence_excerpts": {"deadline": "Different deadline"}},
        {"source_url": "https://example.ac.uk/call"},
        {"evidence_sources": {"deadline": "https://another.example.edu/apply"}},
    ]:
        assert application_cutoff(replace(c, **change)) is None
    with evaluation_date(date(2027, 1, 5)):
        assert application_cutoff(c) is None


@pytest.mark.parametrize("month,day,clock", [(3, 14, "02:30"), (11, 7, "01:30")])
def test_no_nonexistent_or_repeated_times(month, day, clock):
    d = date(2027, month, day)
    name = "March" if month == 3 else "November"
    assert application_cutoff(call(f"Application deadline: {name} {day}, 2027, {clock} PT", d)) is None
