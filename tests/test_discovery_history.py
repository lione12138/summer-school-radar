from datetime import date, timedelta
import json

import pytest

from research_school_radar.discovery_history import backfill_urls, load_misses, recent_misses
from research_school_radar.empty_source_recovery import budgeted_pages
from research_school_radar.search import SearchResult


DAY = date(2026, 12, 27)
URL = "https://lake.edu/school"
TITLE = "Lake Winter School 2027"


def result(url=URL, title=TITLE):
    return SearchResult(title, url, "", "winter")


def capture(**changes):
    outcome = {"url": URL, "fetched": True, "outcome": "hard_conditions", **changes}
    return {
        "generated": DAY.isoformat(), "query_round": 12, "accepted_urls": [URL],
        "results": [{"url": URL, "title": TITLE, "retained": True}], "outcomes": [outcome],
    }


def test_use_only_completed_capture_matching_previous_full_scan(tmp_path):
    manifest = {"mode": "full", "healthy": True, "generated": DAY.isoformat(),
                "ai": {"broad_discovery": {"query_round": 12, "results": 1}}}
    path = tmp_path / f"{DAY}.discovery.json"

    def read(previous=manifest):
        return load_misses(tmp_path, previous, today=DAY, round_number=13)

    assert not read()
    path.write_text("{", encoding="utf-8")
    assert not read()
    for broken in ({"query_round": 13}, {"outcomes": []}, {"results": []}, {"generated": "2026-12-26"}):
        path.write_text(json.dumps({**capture(), **broken}), encoding="utf-8")
        assert not read()
    path.write_text(json.dumps(capture()), encoding="utf-8")
    assert not read(dict(manifest, healthy=False))
    assert not read(dict(manifest, mode="status"))
    hits = [result(URL + "/?utm_source=test", "  lake  WINTER SCHOOL 2027 "), result(URL + "?track=1"),
            result(title="Lake Winter School 2028")]
    assert backfill_urls(hits, read()) == {hits[0].url}


@pytest.mark.parametrize("changes", [
    {"fetched": False}, {"outcome": "published"}, {"outcome": "known_source_page"},
    {"outcome": "audit_rejected"}, {"outcome": "fetch_failed"}, {"outcome": "page_budget"},
    {"tracks": ["other"]}, {"linked_from": "https://lake.edu"},
    {"deadline": "2027-01-03"}, {"deadline": DAY.isoformat()},
])
def test_do_not_delay_unconfirmed_or_urgent_misses(changes):
    assert not recent_misses(capture(**changes), today=DAY, round_number=13)


def test_an_empty_redirected_parent_is_still_a_route_to_a_published_application():
    saved = capture(outcome="no_extraction", resolved_url=URL + "/calls/")
    saved["outcomes"].append({"url": URL + "/apply", "fetched": True, "outcome": "published",
                               "linked_from": URL + "/calls", "deadline": "2026-12-31"})
    assert recent_misses(saved, today=DAY, round_number=13) == {}


def test_skips_never_extend_deadline_or_age_windows_and_a_new_attempt_supersedes_a_miss():
    history = recent_misses(capture(outcome="audit_rejected", audit_fields=["dates"], deadline="2027-01-05"),
                            today=DAY, round_number=13)
    assert history
    skipped = dict(capture(outcome="page_budget", fetched=False), recent_misses=history, query_round=13)
    assert recent_misses(skipped, today=DAY, round_number=14) == history
    assert not recent_misses(skipped, today=DAY + timedelta(days=2), round_number=14)
    retry = dict(skipped, outcomes=[], rechecks=[{"url": URL, "outcome": "fetch_failed"}])
    assert not recent_misses(retry, today=DAY, round_number=14)
    skipped["recent_misses"] = recent_misses(capture(outcome="no_extraction"), today=DAY, round_number=13)
    assert recent_misses(dict(skipped, query_round=15), today=DAY, round_number=16)
    assert not recent_misses(dict(skipped, query_round=16), today=DAY, round_number=17)
    assert not recent_misses(skipped, today=DAY + timedelta(days=8), round_number=14)
    assert not recent_misses(skipped, today=DAY, round_number=15)


def test_only_release_a_held_slot_for_a_strong_call_and_preserve_the_other_winners():
    held = result()
    original = result("https://another.edu/school", "Arctic Winter School")
    other = result("https://other.edu/school", "Winter School")
    research = result("https://biology.edu/reu", "Summer Research Program in Biology")
    weak = result("https://fourth.edu/blog", "Brochure")
    hits = [held, original, other, research, weak]
    assert budgeted_pages(hits, today=DAY, limit=2) == [held, original]
    assert budgeted_pages(hits, today=DAY, limit=2, backfill={URL}) == [original, research]
    assert budgeted_pages([held, weak], today=DAY, limit=1, backfill={URL}) == [held]
    assert budgeted_pages(hits, today=DAY, limit=5, backfill={URL}) == [original, other, research, held, weak]
