"""A catalogue can share a call without granting every row the same evidence."""
from datetime import date

import pytest

from research_school_radar.api_sources import collect_api_candidates
from research_school_radar.collector_north_america import slmath_candidates
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Source
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import build_evidence_packet, RecordAuditConfig
from research_school_radar.scan_quality import build_scan_quality
from research_school_radar.run_date import evaluation_date
from test_north_america_sources import payload

FLYER = "https://www.slmath.org/attachments/Summer_Graduate_Schools_2027.pdf"
CALL = (
    "SLMath Summer Graduate Schools are residential programs for graduate students. "
    "Graduate students from sponsoring institutions are eligible to be nominated. "
    "Graduate students must be nominated by their Director of Graduate Studies "
    "during the enrollment period of December 7, 2026 through February 1, 2027. "
    "SLMath covers local expenses as well as partial travel expenses for accepted students. "
    "SUMMER 2027"
)
TERMS = ("SLMath provides support for up to two students per summer. "
         "All institutions can nominate additional students to attend a summer school "
         "if they pay an attendance fee and also cover the travel expenses of the additional students.")
SCHEDULE = "June 1–11, 2027 Geometry Organizers: Faculty"


def rows(call=CALL, schedule=SCHEDULE, terms=TERMS):
    content = {"results": [{"field_name": "description_tab_content", "value": terms}]}
    return slmath_candidates(payload(), content, {}, as_of=date(2027, 1, 1),
                             flyer=(FLYER, [call, schedule]),
                             source=Source("Official catalogue", "https://www.slmath.org/summer-schools",
                                           "1", "North America", "school"))


def test_one_call_applies_only_to_explicitly_listed_edition():
    other, match = rows()
    assert other.deadline is None and other.mode == "uncertain"
    assert match.deadline == date(2027, 2, 1)
    assert match.application_opens == date(2026, 12, 7)
    assert match.mode == "in-person" and "residential" in match.mode_evidence
    assert "Director of Graduate Studies" in match.eligibility
    assert match.evidence_sources["deadline_evidence"] == FLYER + "#page=1"
    assert match.fee_eur is None
    assert match.identity_key == "slmath:school:2"
    packet = build_evidence_packet(match, [], [], RecordAuditConfig())
    scope = next(item for item in packet if item["kind"] == "funding_scope")
    assert "support for up to two" in scope["text"]
    assert "attendance fee" in scope["text"]
    assert "msri_menus" in scope["source_url"]
    with evaluation_date(date(2027, 1, 1)):
        assert public_tier(apply_hard_filters(match, {})) == "competitive"


@pytest.mark.parametrize("call,schedule", [
    (CALL.replace("2027", "2026"), SCHEDULE),
    (CALL, SCHEDULE.replace("June", "July")),
    (CALL, SCHEDULE.replace("Geometry", "Geometry and Physics")),
    (CALL, SCHEDULE + SCHEDULE),
    (CALL + " Nominations are closed.", SCHEDULE),
    (CALL.replace("residential", "virtual"), SCHEDULE),
    (CALL.replace("December 7", "December 45"), SCHEDULE),
    (CALL.replace("Director of Graduate Studies", "conference chair"), SCHEDULE),
])
def test_shared_notice_cannot_cross_editions_or_invent_admission(call, schedule):
    _, row = rows(call, schedule)
    assert row.deadline is row.funding_available is None
    assert row.mode == "uncertain"


def test_no_award_from_unsupported_or_negated_terms():
    for terms in ("", TERMS + " No financial support is available."):
        _, row = rows(terms=terms)
        assert row.funding_available is None and not row.funding_evidence


def test_slmath_nomination_limits_keep_their_institution_and_exclude_past_prices():
    categories = [
        ("full-level academic sponsors", "six"), ("mid-level academic sponsors", "three"),
        ("entry-level academic sponsors", "two"), ("non-sponsoring U.S. institutions", "one"),
    ]
    clauses = [f"For {name}, SLMath provides support for up to {n} "
               f"{'student' if n == 'one' else 'students'} per summer." for name, n in categories]
    terms = "".join(f"<p><strong>{clause.split(',')[0]}</strong>,{clause.split(',')[1]}</p>" for clause in clauses)
    terms += ("All institutions can nominate additional students to attend a summer school if they pay "
              "an attendance fee of $2,375 (2026 rate, subject to change) and also cover the travel expenses "
              "of the additional students. Those additional students will only be considered after the end "
              "of the open enrollment period and only for schools that have not reached capacity by that time. "
              "Graduate students must be nominated by their Director of Graduate Studies.")
    _, row = rows(terms=terms)
    packet = build_evidence_packet(row, [], [], RecordAuditConfig())
    scope = next(item for item in packet if item["kind"] == "funding_scope")["text"]
    assert all(clause in scope for clause in clauses)
    assert "Director of Graduate Studies" in scope and "not reached capacity" in scope
    assert "attendance fee" in scope and "travel expenses" in scope and "2,375" not in scope
    assert row.fee_eur is None and not row.fee and not row.fee_evidence
    assert "full-level" in row.funding_scope and "non-sponsoring U.S." in row.funding_scope
    assert "提名" in row.financial_note_zh and "6" in row.financial_note_zh
    with evaluation_date(date(2027, 1, 1)):
        assert public_tier(apply_hard_filters(row, {})) == "competitive"
    # A conflict in a single tier must never silently select the first limit.
    _, conflicting = rows(terms=terms + " " + clauses[0].replace("six", "ten"))
    assert conflicting.funding_available is None


def test_registry_passes_row_pages_and_preserves_data_if_pdf_fails(monkeypatch):
    from research_school_radar import collector_north_america as collector
    tab = {"results": [{"field_name": "description_tab_content", "value": TERMS + f'<a href="{FLYER}">PDF</a>'}]}
    monkeypatch.setattr(collector, "_json", lambda url, cache: payload() if url == collector.SLMATH_API else tab)
    source = Source("Registered school", collector.SLMATH_URL, "1.5", "global", "school", collector="slmath")
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        if len(calls) > 1:
            raise ValueError("unavailable")
        return [CALL, SCHEDULE]

    monkeypatch.setattr(collector, "fetch_pdf_pages", fetch)
    outcomes = []
    records, errors = collect_api_candidates({}, [source], outcomes=outcomes)
    assert not errors and len(records) == 2 and records[1].deadline
    first, second = outcomes[0].evidence_pages
    assert first.url != second.url and first.source is second.source is source
    assert records[1].source_layer == "1.5" and records[1].evidence_sources["summary"] == second.url
    records, errors = collect_api_candidates({}, [source])
    assert errors and len(records) == 2 and all(not r.deadline for r in records)
    assert calls == [FLYER, FLYER]


def test_registry_attribution_survives_multiple_same_host_listings(monkeypatch):
    from research_school_radar import collector_north_america as collector
    monkeypatch.setattr(collector, "_json", lambda url, cache: payload() if url == collector.SLMATH_API else {})
    owner = Source("Catalogue", "https://lab.edu/a", "1", "global", "school", collector="slmath")
    other = Source("Events", "https://lab.edu/b", "1", "global", "school")
    records, _ = collect_api_candidates({}, [owner])
    for row in records:
        row.source_url = "https://lab.edu/course/4"
    quality = build_scan_quality(records, [], [owner, other], [])
    assert quality["per_source"][owner.name]["scanner_records"] == 2
    assert quality["per_source"][other.name]["scanner_records"] == 0
