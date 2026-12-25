"""Registration channels on official single-event pages with related events."""
import json
from datetime import date

import pytest

from research_school_radar.discovery_content import prepare_discovery_page
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.run_date import evaluation_date


URL = "https://school.example.edu/field-2028/"
TITLE = "River Systems Winter School 2028"
EVENT = {"@type": "EducationEvent", "url": URL, "name": TITLE,
         "startDate": "2028-02-15", "endDate": "2028-02-20",
         "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
         "eventStatus": "https://schema.org/EventScheduled", "location": "Bergen, Norway"}
RELATED = dict(EVENT, url=URL + "other/", name="Other Spring School 2028",
               startDate="2028-04-10", endDate="2028-04-15")
DATES = "Start Date February 15, 2028 End Date February 20, 2028"
EARLY = "Early registration €380 Until December 18, 2027"
LATE = "Late registration €580 December 19, 2027 – January 30, 2028"
REMOTE = "Virtual participation €90 Registration until February 13, 2028"
BODY = f"{DATES} Location Bergen, Norway Registration Fees {EARLY} {LATE} {REMOTE}"


def extract(text=BODY, events=(RELATED, EVENT), today=date(2028, 1, 18)):
    html = (f'<script type="application/ld+json">{json.dumps(list(events))}</script>'
            f'<main><h1>{TITLE}</h1><p>Research training for doctoral students.</p><p>{text}</p></main>')
    source = Source("Search", URL, "discovery", "global", "search_result")
    page = prepare_discovery_page(Page(URL, "", "", html, source, today))
    with evaluation_date(today):
        row = extract_candidate(page, {})
        return apply_hard_filters(row, {}) if row else None


@pytest.mark.parametrize("events", [(EVENT,), (RELATED, EVENT), (EVENT, RELATED, dict(
    RELATED, name="Another Summer School", url=URL + "third/", startDate="2028-06-01", endDate="2028-06-08"))])
def test_official_ticket_matches_the_current_edition_and_excludes_remote_deadline(events):
    row = extract(events=events)
    assert row.title == TITLE and row.location == "Bergen, Norway" and row.mode == "hybrid"
    assert (row.start_date, row.end_date, row.duration_days) == (date(2028, 2, 15), date(2028, 2, 20), 6)
    assert row.duration_evidence == DATES
    assert row.deadline == date(2028, 1, 30) and row.deadline_evidence == LATE
    assert row.fee_eur == 580 and row.fee_evidence == f"{EARLY} {LATE}"
    assert not row.discovery_verified
    assert extract(events=events, today=date(2028, 2, 1)).deadline_status == "closed"


def test_regular_deadline_with_no_opening_still_comes_from_the_physical_row():
    normal = "Regular registration EUR 580 until January 30, 2028"
    row = extract(BODY.replace(LATE, normal))
    assert row.deadline == date(2028, 1, 30) and row.deadline_evidence == normal
    assert row.fee_eur == 580 and not row.source_conflicts


@pytest.mark.parametrize("events", [
    (), (RELATED,), (EVENT, EVENT), (EVENT, dict(EVENT, url=URL + "second/")),
    (EVENT, dict(RELATED, url=URL)), (EVENT, dict(RELATED, url=URL.rstrip("/"))),
    (dict(EVENT, url="https://different.example.edu/field-2028/"),),
    (dict(EVENT, name="River Systems Winter School 2029"),),
    (dict(EVENT, endDate="2028-02-23"),),
    (dict(EVENT, location="Oslo, Norway"),),
    (dict(EVENT, location=["Bergen, Norway", "Oslo, Norway"]),),
    (dict(EVENT, startDate=["2028-02-15", "2028-03-04"]),),
    (EVENT, dict(RELATED, startDate=EVENT["startDate"], endDate=EVENT["endDate"])),
    (dict(EVENT, eventAttendanceMode="https://schema.org/OnlineEventAttendanceMode"),),
    (dict(EVENT, eventStatus="https://schema.org/EventCancelled"),),
    (dict(EVENT, subEvent=[dict(RELATED)]),),
])
def test_only_one_verified_document_identity_allows_a_ticket_join(events):
    row = extract(events=events)
    assert row is None or (row.source_conflicts and row.deadline is None and row.fee_eur is None)


@pytest.mark.parametrize("text", [
    BODY.replace(EARLY, ""), BODY.replace(LATE, ""), BODY.replace("€90", "free"),
    BODY.replace("December 19", "December 15"), BODY.replace("January 30", "February 16"),
    BODY.replace("€580", "€280"), BODY.replace("February 13", "February 31"),
    BODY + " Regular registration €620 until February 1, 2028",
    BODY + " End Date February 24, 2028",
    BODY + " Application deadline: January 5, 2028",
    BODY + " 18–25 February 2028",
    BODY + " Session 1 and Session 2 are separate tracks.",
    BODY + " The school is now fully online.",
    BODY + " The event is postponed.",
    BODY + " Student registration USD 180 until February 1, 2028.",
])
def test_ambiguous_ticket_never_inherits_virtual_terms(text):
    row = extract(text)
    assert row is None or (row.source_conflicts and row.deadline is None and row.fee_eur is None)
