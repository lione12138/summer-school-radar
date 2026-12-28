from datetime import date
from urllib.parse import urlsplit

import pytest

from research_school_radar.empty_source_recovery import recovery_queries
from research_school_radar.models import Source


def registry(count):
    sources = [Source(f"School {n:02}", f"https://{n}.example.edu/school", "1", "Europe", "university")
               for n in range(count)]
    rows = [dict(name=s.name, status="healthy", coverage_stage="no_extraction",
                 consecutive_empty_scans=6, observed_days={"empty": 2},
                 yield_signal="future_dates_and_call", extraction_blockers=["multiple_periods"]) for s in sources]
    return sources, rows


def plan(sources, rows, number=1, limit=4):
    manifest = {"mode": "full", "source_health": rows, "ai": {"broad_discovery": {"query_round": number - 1}}}
    result = recovery_queries(sources, {"mode": "status-refresh", "source_scan": manifest},
                              today=date(2026, 12, 28), limit=limit)
    assert len({urlsplit(s.url).hostname.removeprefix("www.") for s, _ in result}) == len(result)
    assert len(result) <= limit
    return [s.name for s, _ in result]


def test_one_slot_visits_each_real_gap_while_the_other_three_complete_a_full_cycle():
    sources, rows = registry(16)
    for row in rows[-4:]:
        row["extraction_blockers"] = ["programme_type_unconfirmed"]
    rows[-1]["extraction_blockers"] = ["research_cohort_unconfirmed"]
    rounds = [plan(sources, rows, number=n) for n in range(13, 17)]
    assert [r[0] for r in rounds] == [s.name for s in sources[-4:]]
    assert [name for r in rounds for name in r[1:]] == [s.name for s in sources[:12]]
    assert plan(sources, rows, number=13) == rounds[0]


@pytest.mark.parametrize("update", [
    {"observed_days": {"empty": 1, "scanned": 20}},
    {"observed_days": None},
    {"yield_signal": "future_dates"},
    {"yield_signal": "application_signal"},
    {"extraction_blockers": ["multiple_periods"]},
    {"extraction_blockers": ["excluded_programme_or_mode"]},
    {"extraction_blockers": ["programme_type_unconfirmed", "missing_title"]},
    {"coverage_stage": "listing_empty"},
    {"status": "failed"},
    {"stale_if_error": True},
    {"consecutive_empty_scans": 2},
])
def test_priority_requires_independent_empty_days_and_one_recoverable_gap(update):
    sources, rows = registry(7)
    rows[-1]["extraction_blockers"] = ["programme_type_unconfirmed"]
    rows[-1].update(update)
    assert plan(sources, rows) == [s.name for s in sources[:4]]


def test_duplicate_host_uses_its_evidence_backed_query_and_spare_slots_return_to_the_pool():
    sources, rows = registry(6)
    sources[-1].url = "https://www.0.example.edu/other"
    for row in rows[-4:]:
        row["extraction_blockers"] = ["missing_title"]
    first, second = plan(sources, rows), plan(sources, rows, number=2)
    assert len(first) == len(second) == 4
    assert set(first + second) == {s.name for s in sources[1:]}


def test_one_slot_or_legacy_manifests_keep_original_rotation():
    sources, rows = registry(7)
    rows[-1]["extraction_blockers"] = ["research_cohort_unconfirmed"]
    assert [plan(sources, rows, limit=1, number=n)[0] for n in range(1, 8)] == [s.name for s in sources]
    legacy = [dict(name=s.name, consecutive_empty_scans=6) for s in sources]
    assert plan(sources, legacy, number=2) == [s.name for s in sources[4:] + sources[:1]]
    assert not plan(sources, rows, limit=0)
