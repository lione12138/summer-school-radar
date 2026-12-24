"""Each fact from a sibling page needs its own literal, budgeted official evidence."""
from dataclasses import replace

import pytest

from research_school_radar.ai_cache import AICache
from research_school_radar.ai_home import merge_ai_for_homepage
from research_school_radar.discovery_input import verified_discovery_claims
from research_school_radar.evidence import record_origin, supplement_sources
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet, run_record_audit
from test_ai_home import _field, _item
from test_linked_audit import APPLICATION, DATES, DEADLINE, SCHEDULE, _linked, _page
from test_record_audit import PROFILE, StubClient


CALENDAR = SCHEDULE + "dates/"
FAQ = SCHEDULE + "faq/"
INTRO = "Example AI Summer School is a research course hosted by the University AI Lab."
APPLY = "Apply here to join the Example AI Summer School."
FEE = "Registration is free but compulsory."
AID = "No additional travel funding is available."
ENTRY = "Only PhD students in computer science may apply."
CONFIG = RecordAuditConfig(max_evidence_snippets=7, max_chars_per_snippet=240, max_total_evidence_chars=1200)


def _edition():
    candidate = replace(_linked(), fee_evidence=FEE, funding_evidence=AID, eligibility=ENTRY)
    for field, url, quote in (
        ("duration", CALENDAR, DATES), ("deadline", CALENDAR, DEADLINE),
        ("fee", FAQ, FEE), ("funding", FAQ, AID), ("eligibility", FAQ, ENTRY),
    ):
        record_origin(candidate, field, url)
        candidate.evidence_excerpts[field] = quote
    # Deliberately separate each literal and surround it with distracting terms.
    gap = "Registration fees and funding. " * 50
    pages = [_page(FAQ, gap.join((FEE, AID, ENTRY))), _page(CALENDAR, gap.join((DATES, DEADLINE))),
             _page(SCHEDULE, INTRO), _page(APPLICATION, APPLY)]
    return candidate, pages


def _claims(packet):
    def cite(url, quote):
        row = next(item for item in packet if item["source_url"] == url and quote in item["text"])
        return {"verified": True, "evidence_ids": [row["id"]], "quote": quote}

    return {"verdict": "pass", "issues": [], "discovery_verification": {
        "official_source": cite(SCHEDULE, INTRO), "research_training": cite(SCHEDULE, INTRO),
        "application_link": cite(APPLICATION, APPLY),
    }}


def test_dates_and_faq_share_the_limited_packet_with_both_primary_documents():
    candidate, pages = _edition()
    packet = build_evidence_packet(candidate, pages, [], CONFIG)
    assert len(packet) == 7 and sum(len(row["text"]) for row in packet) <= CONFIG.max_total_evidence_chars
    assert all(row["kind"] == "official_page" for row in packet)
    assert packet == build_evidence_packet(candidate, pages[::-1], [], CONFIG)
    client = StubClient(_claims(packet))
    [audit] = run_record_audit([candidate], pages, client=client, config=CONFIG)
    assert audit["discovery_verified"] and not audit["gate_publication"]
    assert "supplement_sources" in client.prompts[0] and "from the application URL itself" in client.prompts[0]


def test_dates_page_does_not_displace_the_homepage_application_instructions():
    candidate, pages = _edition()
    candidate.application_link = SCHEDULE
    pages = [*pages[:2], _page(SCHEDULE, INTRO + " " + APPLY)]
    config = replace(CONFIG, max_evidence_snippets=6)
    packet = build_evidence_packet(candidate, pages, [], config)
    homepage = next(row for row in packet if row["source_url"] == SCHEDULE)
    assert INTRO in homepage["text"] and APPLY in homepage["text"]
    claim = {"verified": True, "quote": INTRO, "evidence_ids": [homepage["id"]]}
    response = {"verdict": "pass", "issues": [], "discovery_verification": {
        "official_source": claim, "research_training": claim, "application_link": {**claim, "quote": APPLY},
    }}
    assert verified_discovery_claims(response, packet, candidate)
    for field in ("fee", "deadline"):
        excerpt = candidate.evidence_excerpts.pop(field)
        assert not verified_discovery_claims(response, packet, candidate)
        candidate.evidence_excerpts[field] = excerpt


def test_independent_deadline_must_be_explicit_and_cannot_verify_the_application_url():
    candidate, pages = _edition()
    record_origin(candidate, "duration", SCHEDULE)
    pages[2] = _page(SCHEDULE, DATES + " " + INTRO)
    packet = build_evidence_packet(candidate, pages, [], CONFIG)
    response = _claims(packet)
    assert verified_discovery_claims(response, packet, candidate)
    deadline = next(row for row in packet if DEADLINE in row["text"])
    response["discovery_verification"]["application_link"] = {
        "verified": True, "evidence_ids": [deadline["id"]], "quote": DEADLINE,
    }
    assert not verified_discovery_claims(response, packet, candidate)
    del candidate.evidence_excerpts["deadline"]
    assert not verified_discovery_claims(_claims(packet), packet, candidate)


@pytest.mark.parametrize("literal", [DATES, DEADLINE, FEE, AID, ENTRY, INTRO, APPLY])
def test_wrong_page_or_truncated_quote_never_proves_a_supplement(literal):
    candidate, pages = _edition()
    packet = build_evidence_packet(candidate, pages, [], CONFIG)
    payload = _claims(packet)
    row = next(item for item in packet if literal in item["text"])
    packet.append({**row, "id": "field", "kind": "fee_evidence"})
    row["text"] = row["text"].replace(literal, literal[:-1])
    if literal not in (INTRO, APPLY):
        next(item for item in packet if item["source_url"] == APPLICATION)["text"] += literal
    assert not verified_discovery_claims(payload, packet, candidate)


@pytest.mark.parametrize("failure", ["missing", "stale", "layer", "shared", "budget", "no_origin", "alias", "blank"])
def test_incomplete_official_evidence_blocks_even_a_pass_verdict(failure):
    candidate, pages = _edition()
    if failure == "missing":
        pages.pop(0)
    elif failure == "stale":
        pages[0].stale_if_error = True
    elif failure == "layer":
        pages[0].source = replace(pages[0].source, layer="1")
    elif failure == "no_origin":
        del candidate.evidence_sources["fee"]
    elif failure == "alias":
        candidate.evidence_sources["fee_eur"] = CALENDAR
    elif failure == "blank":
        candidate.evidence_excerpts["fee"] = ""
    excluded = frozenset({(True, FAQ)}) if failure == "shared" else frozenset()
    config = replace(CONFIG, max_evidence_snippets=6) if failure == "budget" else CONFIG
    packet = build_evidence_packet(candidate, pages, [], config, shared_docs=excluded)
    claim = {"verified": True, "quote": packet[0]["text"][:40], "evidence_ids": [packet[0]["id"]]}
    response = {"verdict": "pass", "discovery_verification": dict.fromkeys(
        ("official_source", "research_training", "application_link"), claim,
    )}
    if failure != "budget":
        response = _claims(packet)
    assert not verified_discovery_claims(response, packet, candidate)


@pytest.mark.parametrize("url", ["https://[broken", "http://school.example.edu/fees/", "https://other.edu/fees/"])
def test_malformed_or_foreign_origin_has_no_fallback(url):
    candidate, _ = _edition()
    record_origin(candidate, "fee", url)
    assert supplement_sources(candidate)["fee"] == ""


def test_cached_approval_is_bound_to_supplement_excerpts_even_inside_the_same_window(tmp_path):
    candidate, pages = _edition()
    pages[0].text = " ".join((FEE, AID, ENTRY))
    packet = build_evidence_packet(candidate, pages, [], CONFIG)
    client = StubClient(_claims(packet))
    cache = AICache(enabled=True, directory=tmp_path)

    def audit():
        return run_record_audit([candidate], pages, client=client, cache=cache, config=CONFIG)[0]

    assert audit()["discovery_verified"] and audit()["cache_hit"]
    candidate.evidence_excerpts["fee"] = FEE[:-1]
    assert packet == build_evidence_packet(candidate, pages, [], CONFIG)
    assert not audit()["cache_hit"] and client.calls == 2


def test_supplement_ai_cannot_lend_fields_or_override_a_confirmed_zero_fee():
    candidate, _ = _edition()
    candidate.location = ""
    foreign_ai = {**_item(FAQ), "source_layer": "discovery"}
    [display] = merge_ai_for_homepage([candidate], [foreign_ai], PROFILE)
    assert not display.location and display.fee_eur == 0
    primary_ai = {**_item(SCHEDULE), "source_layer": "discovery"}
    primary_ai["llm_extraction"]["application_url"] = _field(CALENDAR)
    [display] = merge_ai_for_homepage([candidate], [primary_ai], PROFILE)
    assert display.location == "Brussels, Belgium" and not candidate.location
    assert display.fee_eur == 0 and display.fee_evidence == FEE and display.application_link == APPLICATION
    assert supplement_sources(display) == supplement_sources(candidate)
