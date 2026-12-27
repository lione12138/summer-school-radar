from datetime import date

from research_school_radar.empty_source_recovery import recovery_queries
from research_school_radar.extract import sample_candidate
from research_school_radar.models import Page, Source
from research_school_radar.run_date import evaluation_date
from research_school_radar.source_yield import record_signal, summarize_yield

DAY = date(2026, 12, 27)


def source(n):
    return Source("Math REU " + str(n), f"https://www.{n}.edu/reu", "1", "US", "university")


def test_yield_counts_sources_not_pages_and_never_combines_unrelated_dates():
    def page(n, text):
        return Page("", "Summer School", text, "", source(n), DAY)
    pages = [
        page(1, "Applications close March 1, 2027. School dates: July 2-9, 2027."),
        page(2, "Application deadline: March 1, 2027."), page(2, "School dates: July 2-9, 2027."),
        page(3, "School dates: July 2-9, 2026."),
        page(4, "Copyright 2027. Subscribe to our newsletter."),
        page(5, "How to apply"),
    ]
    rows = [dict(name=source(n).name, status="healthy", coverage_stage="no_extraction") for n in range(1, 9)]
    rows[5].update(coverage_stage="records_found", public_open_records=2)
    rows[6].update(coverage_stage="records_found", public_open_records=0)
    rows[7].update(status="failed", stale_if_error=True)
    with evaluation_date(DAY):
        counts = summarize_yield(rows, pages, {source(7).name: "missing_attendance"})
    assert counts == {key: 1 for key in ("future_dates_and_call", "future_dates", "past_dates_only",
                                         "no_dated_signal", "application_signal", "published_open",
                                         "missing_attendance", "unavailable")}
    assert "newsletter" not in str(rows)


def test_unpublished_scanner_signals_are_not_promoted_to_public():
    example = sample_candidate({})
    example.deadline_status = "open"
    example.failed_hard_conditions = ["in-person status is uncertain"]
    assert record_signal([example]) == "missing_attendance"
    example.failed_hard_conditions.append("duration is uncertain")
    assert record_signal([example]) == "open_with_blockers"
    example.failed_hard_conditions = []
    assert record_signal([example]) == "open_scanner_record"
    example.deadline_status = "closed"
    assert record_signal([example]) == "closed_only"


def test_targeted_recovery_respects_cap_empty_notices_failures_and_previous_day():
    rows = [dict(name=source(n).name, consecutive_empty_scans=4,
                 coverage_stage="no_extraction", yield_signal="future_dates") for n in range(8)]
    rows[0].update(coverage_stage="listing_empty")
    rows[1].update(status="failed")
    rows[2].update(stale_if_error=True)
    rows[3].update(coverage_stage="collector_empty")
    rows[4].update(consecutive_empty_scans=1)
    plan = recovery_queries([source(n) for n in range(8)], {"mode": "full", "source_health": rows}, today=DAY)
    assert [s.name for s, _ in plan] == [source(n).name for n in [5, 6, 7]]
    for s, query in plan:
        assert query.startswith("site:" + s.name[-1] + ".edu 2027")
        assert '"REU"' in query and '"deadline"' in query
