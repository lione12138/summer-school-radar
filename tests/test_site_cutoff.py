from dataclasses import replace
from datetime import date
from urllib.parse import parse_qs, unquote, urlsplit

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.models import ProgrammeSession
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_components import candidate_deadline_cell
from research_school_radar.site_cutoff import application_cutoff, shared_session_clock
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


def test_numeric_window_is_tied_to_the_application_portal_and_official_day():
    link = "https://etap.nsf.gov/award/11/opportunity/22"
    quote = "Application Window 12/01/2026 - 02/12/2027 11:59 PM ET"
    c = replace(call(quote, date(2027, 2, 12)), application_link=link, evidence_sources={"deadline": link})
    assert application_cutoff(c)["beijing"] == "2027-02-13 12:59"
    for change in (
        dict(application_link=link + "0"), dict(evidence_sources={}), dict(deadline=date(2027, 12, 2)),
        dict(application_opens=date(2026, 11, 30)), dict(deadline_evidence=quote.replace("12/01", "12/32")),
        dict(deadline_evidence=quote.replace("12/01/2026", "03/01/2027")),
        dict(deadline_evidence="Housing " + quote),
    ):
        assert application_cutoff(replace(c, **change)) is None


@pytest.mark.parametrize("quote,day,beijing", [
    ("Applications will close on February 10th at 11:59pm Eastern Time. … "
     "The application review will begin on February 11, 2027", date(2027, 2, 10), "2027-02-11 12:59"),
    ("Apply now for the Summer 2027 program. We are accepting applications through "
     "Wednesday, January 20th at 11:59 p.m. ET", date(2027, 1, 20), "2027-01-21 12:59"),
])
def test_yearless_student_clock_needs_an_explicit_anchor_in_the_same_call(quote, day, beijing):
    c = replace(call(quote, day), source_layer="1", programme_key="summer-reu",
                start_date=date(2027, 6, 1), end_date=date(2027, 7, 23))
    assert application_cutoff(c)["beijing"] == beijing
    for change in (
        dict(deadline_evidence=quote.replace("2027", "2026")), dict(programme_key=""),
        dict(deadline_evidence=quote.replace("10th", "10st").replace("20th", "20st")),
        dict(deadline_evidence="Priority " + quote), dict(start_date=date(2028, 6, 1)),
        dict(deadline_evidence=quote.replace("February 11", "February 12").replace("Wednesday", "Monday")),
    ):
        assert application_cutoff(replace(c, **change)) is None


@pytest.mark.parametrize("heading,day,host,venue,utc", [
    ("Application Deadline: January 3, 2027 at 5:00pm CST", date(2027, 1, 3),
     "example.edu", "College Station, Texas", "2027-01-03T23:00:00Z"),
    ("application deadline, which is January 29, 2027 at 11:59 p.m. EST.", date(2027, 1, 29),
     "example.org", "New York, NY", "2027-01-30T04:59:00Z"),
    ("Application deadline February 15, 2027 4:00pm ET.", date(2027, 2, 15),
     "example.edu", "", "2027-02-15T21:00:00Z"),
    ("The deadline for submitting the applications is Friday, 26 February 2027 by 23:59 (GMT)",
     date(2027, 2, 26), "example.ac.uk", "Cambridge", "2027-02-26T23:59:00Z"),
])
def test_zoned_application_instructions(heading, day, host, venue, utc):
    c = replace(call(heading, day), source_url=f"https://{host}/apply", location=venue)
    assert application_cutoff(c)["utc"] == utc


@pytest.mark.parametrize("host,location,zone", [
    ("example.edu", "College Station, Texas", "CST"), ("example.edu", "College Station, Texas", "EST"),
    ("example.cn", "Beijing, China", "CST"), ("example.org", "Sydney, Australia", "EST"),
    ("example.edu", "Los Angeles, California", "CDT"), ("example.org", "New York, NY", "CDT"),
])
def test_ambiguous_or_out_of_season_labels_never_force_a_time(host, location, zone):
    c = call(f"Application Deadline: June 3, 2027 at 5:00pm {zone}", date(2027, 6, 3))
    assert application_cutoff(replace(c, source_url=f"https://{host}/apply", location=location)) is None


def test_shared_clock_needs_a_common_complete_window_and_agreement_from_every_session():
    day = date(2027, 1, 8)
    quote = "Application Period Monday, November 9, 2026, 9:00 a.m. (JST)–Friday, January 8, 2027, 9:00 AM (JST)"
    c = call(quote, day)
    sessions = [ProgrammeSession(name, date(2027, month, 1), date(2027, month, 15), day)
                for name, month in (("Lab", 6), ("Lectures", 7))]
    c = replace(c, sessions=sessions, programme_key="paired", source_layer="1",
                start_date=sessions[0].start_date, end_date=sessions[1].end_date,
                opening_evidence=quote, application_opens=date(2026, 11, 9),
                evidence_sources={"deadline": c.application_link, "opening_evidence": c.application_link})
    item = _public_record(c, None)
    assert item["application_cutoff"] == {
        "utc": "2027-01-08T00:00:00Z", "official": "09:00 JST", "beijing": "2027-01-08 08:00",
    }
    assert "DTSTART:20270108T000000Z" in unquote(candidate_deadline_cell(c))
    proof = {"text": quote, "url": c.application_link}
    assert shared_session_clock(item, proof)
    assert not shared_session_clock(item, {**proof, "text": quote.replace("9:00 AM", "8:00 AM")})
    assert not shared_session_clock({**item, "sessions": item["sessions"] + [{}]}, proof)
    for edit in (
        dict(sessions=sessions[:1]), dict(sessions=[sessions[0], replace(sessions[1], application_deadline=None)]),
        dict(sessions=[sessions[0], replace(sessions[1], application_deadline=date(2027, 1, 7))]),
        dict(application_opens=date(2026, 11, 8)), dict(opening_evidence=""), dict(evidence_sources={}),
        dict(evidence_sources={"deadline": c.application_link, "opening_evidence": c.source_url}),
        dict(deadline_evidence="Application deadline: January 8, 2027 9:00 AM JST"),
    ):
        assert application_cutoff(replace(c, **edit)) is None
    for changed in (quote.replace("Monday", "Tuesday"), quote.replace("JST", "UTC", 1),
                    quote.replace("Friday", "Monday"), quote.replace("9:00 AM", "midnight")):
        assert application_cutoff(replace(c, deadline_evidence=changed, opening_evidence=changed)) is None
