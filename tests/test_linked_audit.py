"""Scheduled and application dates must retain their own official pages."""

from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.discovery_input import verified_discovery_claims
from research_school_radar.evidence import document_key, record_origin
from research_school_radar.models import Page, Source
from research_school_radar.record_audit import (
    RecordAuditConfig, build_evidence_packet, run_record_audit,
)
from test_record_audit import StubClient, _candidate


SCHEDULE = "https://school.example.edu/summer-2099/"
APPLICATION = SCHEDULE + "application/"
DATES = "10–14 August 2099"
DEADLINE = "Application deadline: 1 July 2099"
CALL = f"Apply here for the University AI Summer School. {DEADLINE}."
COURSE = f"University AI Lab hosts a research summer school from {DATES} in Bristol."


def _linked(primary=SCHEDULE):
    candidate = replace(
        _candidate(), source_layer="discovery", source_url=primary, application_link=APPLICATION,
        deadline_evidence=DEADLINE, duration_evidence=DATES,
    )
    record_origin(candidate, "deadline", APPLICATION)
    record_origin(candidate, "duration", SCHEDULE)
    return candidate


def _page(url, text):
    source = Source("Discovery: School", url, "discovery", "global", "search_result")
    # Make competing application and fee windows crowd out the actual dates.
    noise = "Registration fee, venue and travel funding. " * 100
    return Page(url, "AI Summer School", noise + text + noise, "", source, date(2099, 1, 1))


def _claims(packet):
    def cite(text):
        row = next(e for e in packet if e["kind"] == "official_page" and text in e["text"])
        return {"verified": True, "evidence_ids": [row["id"]], "quote": text}
    return {"verdict": "pass", "issues": [], "discovery_verification": {
        "official_source": cite(COURSE), "research_training": cite(COURSE), "application_link": cite(CALL),
    }}


@pytest.mark.parametrize("primary", [APPLICATION, SCHEDULE])
def test_audit_reserves_both_literal_date_windows_in_either_direction(primary):
    candidate = _linked(primary)
    pages = [_page(SCHEDULE, COURSE), _page(APPLICATION, CALL)]
    if primary == APPLICATION:
        pages.reverse()
    config = RecordAuditConfig(max_evidence_snippets=2, max_chars_per_snippet=250, max_total_evidence_chars=400)
    packet = build_evidence_packet(candidate, pages, [], config)
    assert len(packet) == 2 and sum(len(e["text"]) for e in packet) <= 400
    assert {e["source_url"] for e in packet if e["kind"] == "official_page"} == {SCHEDULE, APPLICATION}
    client = StubClient(_claims(packet))
    [audit] = run_record_audit([candidate], pages, client=client, config=config)
    assert audit["discovery_verified"] and not audit["gate_publication"]
    assert "from the application URL itself" in client.prompts[0]


def test_schedule_cannot_verify_the_application_route_even_when_both_pages_were_fetched():
    candidate = _linked()
    packet = build_evidence_packet(candidate, [_page(APPLICATION, CALL), _page(SCHEDULE, COURSE)], [], RecordAuditConfig())
    payload = _claims(packet)
    claims = payload["discovery_verification"]
    claims["application_link"] = claims["research_training"]
    assert not verified_discovery_claims(payload, packet, candidate)


def test_missing_official_date_blocks_publication_despite_a_matching_field_excerpt():
    candidate = _linked()
    pages = [_page(APPLICATION, CALL), _page(SCHEDULE, COURSE.replace(DATES, "dates to be confirmed"))]
    packet = build_evidence_packet(candidate, pages, [], RecordAuditConfig())
    assert any(row["kind"] == "duration_evidence" and row["text"] == DATES for row in packet)
    app = next(row for row in packet if row["kind"] == "official_page" and CALL in row["text"])
    claim = {"verified": True, "quote": CALL, "evidence_ids": [app["id"]]}
    payload = {"verdict": "pass", "issues": [], "discovery_verification": dict.fromkeys(
        ("official_source", "research_training", "application_link"), claim,
    )}
    [audit] = run_record_audit([candidate], pages, client=StubClient(payload), config=RecordAuditConfig())
    assert audit["gate_publication"] and audit["verdict"] == "reject"


@pytest.mark.parametrize("failure", ["absent", "shared", "incorrect_dates", "incorrect_deadline", "budget", "layer"])
def test_split_evidence_cannot_pass_on_an_incomplete_packet(failure):
    candidate = _linked()
    config = RecordAuditConfig(max_evidence_snippets=1 if failure == "budget" else 9)
    app, schedule = _page(APPLICATION, CALL), _page(SCHEDULE, COURSE)
    shared = set()
    if failure == "shared":
        shared.add((True, document_key(SCHEDULE)))
    elif failure == "incorrect_dates":
        schedule = _page(SCHEDULE, COURSE.replace(DATES, "20–24 August 2099"))
    elif failure == "incorrect_deadline":
        app = _page(APPLICATION, CALL.replace(DEADLINE, "Application deadline: 5 July 2099"))
    elif failure == "layer":
        schedule.source = replace(schedule.source, layer="1")
    packet = build_evidence_packet(candidate, [app] if failure == "absent" else [app, schedule],
                                   [], config, shared_docs=frozenset(shared))
    # Valid quotes and IDs on the application page alone cannot prove the dates.
    item = next(row for row in packet if row["kind"] == "official_page" and row["source_url"] == APPLICATION)
    claim = {"verified": True, "quote": item["text"][:50], "evidence_ids": [item["id"]]}
    payload = {"verdict": "pass", "issues": [], "discovery_verification": dict.fromkeys(
        ("official_source", "research_training", "application_link"), claim,
    )}
    assert not verified_discovery_claims(payload, packet, candidate)
