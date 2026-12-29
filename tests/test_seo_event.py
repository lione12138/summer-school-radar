from dataclasses import replace
from datetime import date
import json

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.models import ProgrammeSession
from research_school_radar.site_components import public_location
from research_school_radar.site_history import refresh_retained_editions
from research_school_radar.site_seo import SITE_URL, event_jsonld_block


SOURCE = "https://example.org/school"
FORM = "https://example.org/apply"


@pytest.fixture
def school():
    return replace(
        sample_candidate({}), application_link=FORM, source_url=SOURCE,
        start_date=date(2027, 7, 1), end_date=date(2027, 7, 11), deadline=date(2027, 1, 1),
    )


def _event(html):
    return json.loads(BeautifulSoup(html, "html.parser").select_one('script[type="application/ld+json"]').string)


@pytest.mark.parametrize("fee,fee_eur,status", [
    ("JPY 57,600", 345.60, "open"),
    ("Registration is free but compulsory", 0, "open"),
    ("EUR 200 or EUR 600", 200, "open"),
    ("EUR 150", 150, "closed"),
    ("EUR 150", 150, "not_open"),
    ("EUR 150", 150, "open"),
])
def test_programme_fees_and_applications_are_not_ticket_offers(school, fee, fee_eur, status):
    candidate = replace(school, fee=fee, fee_eur=fee_eur, deadline_status=status)
    event = _event(event_jsonld_block(candidate, public_location=public_location))
    assert event["@type"] == "EducationEvent"
    assert event["sameAs"] == SOURCE
    assert event["startDate"] == "2027-07-01" and event["endDate"] == "2027-07-11"
    assert "offers" not in event and "potentialAction" not in event
    assert "eventStatus" not in event


@pytest.mark.parametrize("mode,expected", [
    ("hybrid", "https://schema.org/MixedEventAttendanceMode"),
    ("in-person", "https://schema.org/OfflineEventAttendanceMode"),
    ("uncertain", None),
])
def test_attendance_and_source_require_evidence(school, mode, expected):
    candidate = replace(school, mode=mode, source_url="javascript:void(0)")
    event = _event(event_jsonld_block(candidate, public_location=public_location))
    assert event.get("eventAttendanceMode") == expected
    assert "sameAs" not in event
    assert "address" not in event["location"]


def test_only_physical_programmes_with_fixed_ordered_dates_emit_events(school):
    for candidate in (
        replace(school, mode="online"), replace(school, end_date=None),
        replace(school, start_date=date(2027, 8, 1)), replace(school, flexible_research_dates=True),
    ):
        assert not event_jsonld_block(candidate, public_location=public_location)


def test_selected_session_dates_are_preserved(school):
    sessions = [
        ProgrammeSession("A", date(2027, 7, 1), date(2027, 7, 3)),
        ProgrammeSession("B", date(2027, 7, 9), date(2027, 7, 11)),
    ]
    event = _event(event_jsonld_block(replace(school, sessions=sessions), public_location=public_location))
    assert "duration" not in event
    assert [s["startDate"] for s in event["subEvent"]] == ["2027-07-01", "2027-07-09"]


def test_archive_replaces_stale_form_and_mode_and_retires_session_offers(tmp_path):
    path = "opportunities/previous.html"
    target = tmp_path / path
    target.parent.mkdir()
    stale = {"@type": "EducationEvent", "offers": {"price": "0"}, "potentialAction": {"url": FORM}}
    event = dict(stale, url=SITE_URL + path, mainEntityOfPage=SITE_URL + path, sameAs=FORM,
                 eventAttendanceMode="https://schema.org/OfflineEventAttendanceMode", subEvent=[stale])
    target.write_text(
        f'<script type="application/ld+json">{json.dumps(event)}</script>'
        '<header class="detail-header"><span class="status-badge">Open</span></header>', encoding="utf-8",
    )
    edition = {"id": "school:2026", "detail_path": path, "deadline_status": "closed", "mode": "hybrid",
               "official_url": FORM, "source_url": SOURCE, "application_url": FORM}
    programme = {"title": "School", "organizer": "University", "slug": "school", "editions": [edition]}
    refresh_retained_editions(tmp_path, [programme], [])
    data = _event(target.read_text(encoding="utf-8"))
    assert data["url"] == data["mainEntityOfPage"] == SITE_URL + "en/" + path
    assert data["sameAs"] == SOURCE
    assert data["eventAttendanceMode"] == "https://schema.org/MixedEventAttendanceMode"
    for item in [data, *data["subEvent"]]:
        assert "offers" not in item and "potentialAction" not in item


def test_archive_does_not_reissue_form_or_default_to_offline_when_evidence_is_missing(tmp_path):
    path = "opportunities/unknown.html"
    target = tmp_path / path
    target.parent.mkdir()
    event = {
        "@type": "Event", "sameAs": FORM, "eventStatus": "https://schema.org/EventScheduled",
        "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
    }
    target.write_text(
        f'<script type="application/ld+json">{json.dumps(event)}</script>'
        '<header class="detail-header"><span class="status-badge">Open</span></header>'
        f'<a data-i18n="action.official.programme" href="{FORM}">Official page</a>', encoding="utf-8",
    )
    edition = {"id": "unknown:2026", "detail_path": path, "deadline_status": "closed",
               "official_url": FORM, "application_url": FORM}
    programme = {"title": "School", "organizer": "University", "slug": "school", "editions": [edition]}
    refresh_retained_editions(tmp_path, [programme], [])
    data = _event(target.read_text(encoding="utf-8"))
    assert data["@type"] == "Event"
    assert {"sameAs", "eventAttendanceMode", "eventStatus"}.isdisjoint(data)
