"""Only validated private search batches may advance the quota audit's rotation."""
from datetime import date, timedelta
import json

import pytest

from research_school_radar import cli, quota_audit
from research_school_radar.discovery_history import backfill_urls, private_rotation
from research_school_radar.empty_source_recovery import discovery_round, recovery_queries
from research_school_radar.models import Page, Source
from research_school_radar.search import SearchResult


DAY = date(2026, 12, 30)
URL = "https://example.edu/summer-school"
TITLE = "Research Summer School 2027"


def save(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def files(tmp_path):
    work = tmp_path / "logs/quota-audit"
    reports = work / "reports"
    reports.mkdir(parents=True)
    (tmp_path / "data").mkdir()
    paths = {"production": tmp_path / "data/latest_scan_manifest.json", "marker": work / "latest.json",
             "manifest": reports / "2026-12-28.manifest.json", "capture": reports / "2026-12-28.discovery.json"}
    stats = {"query_round": 13, "queries": 1, "results": 1, "prefilter_passed": 1, "results_accepted": 1}
    save(paths["production"], {"mode": "full", "healthy": True, "generated": "2026-12-27",
                               "ai": {"broad_discovery": {"query_round": 12}},
                               "source_health": [{"name": str(n), "consecutive_empty_scans": 5} for n in range(8)]})
    private = {"generated": "2026-12-28", "mode": "quota_audit", "published": False}
    save(paths["marker"], dict(private, serper_enabled=True, discovery=stats))
    save(paths["manifest"], dict(private, healthy=True, ai={"broad_discovery_enabled": True, "broad_discovery": stats}))
    save(paths["capture"], {
        "generated": "2026-12-28", "query_round": 13, "search_errors": [], "queries": ["school"],
        "accepted_urls": [URL], "selected_urls": [URL],
        "results": [{"url": URL, "title": TITLE, "retained": True}],
        "outcomes": [{"url": URL, "fetched": True, "outcome": "no_extraction"}],
    })
    return paths


def resume(files, day=DAY):
    return private_rotation(files["marker"].parent, files["production"], today=day)


def test_private_and_production_rotation_remain_independent(files):
    before = {p: p.read_bytes() for p in files.values()}
    rotation = resume(files)
    assert rotation.round_number == 14
    hit = SearchResult(TITLE, URL, "", "school")
    assert backfill_urls([hit], rotation.misses) == {URL}
    assert not backfill_urls([SearchResult(TITLE + " revised", URL, "", "school")], rotation.misses)
    # The rotation can continue after rankings have expired.
    assert resume(files, DAY + timedelta(days=8)).misses == {}
    assert resume(files, date(2026, 12, 28)) is None
    assert resume(files, date(2026, 12, 27)) is None
    assert discovery_round(json.loads(before[files["production"]])) == 13
    assert {p: p.read_bytes() for p in files.values()} == before


@pytest.mark.parametrize("name", ["marker", "capture", "manifest", "production"])
def test_unavailable_or_corrupt_inputs_cannot_advance_a_search(files, name):
    files[name].write_text("{", encoding="utf-8")
    assert resume(files) is None
    files[name].unlink()
    assert resume(files) is None


@pytest.mark.parametrize("name,changes", [
    ("production", {"generated": "2026-12-29"}), ("production", {"healthy": False}),
    ("production", {"ai": {"broad_discovery": {"query_round": 13}}}),
    ("marker", {"published": True}), ("marker", {"serper_enabled": False}),
    ("manifest", {"mode": "full"}), ("manifest", {"healthy": False}),
    ("manifest", {"generated": "2026-12-27"}), ("manifest", {"ai": {"broad_discovery": {}}}),
    ("capture", {"query_round": 12}), ("capture", {"generated": "2026-12-27"}),
    ("capture", {"search_errors": ["timeout"]}), ("capture", {"queries": []}),
    ("capture", {"results": []}), ("capture", {"outcomes": []}),
    ("capture", {"selected_urls": []}), ("capture", {"accepted_urls": []}),
])
def test_partial_stale_or_mismatched_batches_do_not_supply_history(files, name, changes):
    path = files[name]
    save(path, {**json.loads(path.read_bytes()), **changes})
    assert resume(files) is None


def test_quota_collection_advances_both_search_families_and_empty_sources(files, monkeypatch, tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    for name in ("profile", "ai"):
        (config / f"{name}.yaml").write_text("{}", encoding="utf-8")
    groups = {"schools": [f"query-{n}" for n in range(80)]}
    save(config / "queries.yaml", {"queries": groups})
    save(tmp_path / "data/latest_sources.json", [])
    save(tmp_path / "data/latest_candidates.json", {})
    original = files["production"].read_bytes()
    sources = [Source(str(n), f"https://school-{n}.edu/", "1", "Europe", "university") for n in range(8)]
    production_hosts = [s.name for s, _ in recovery_queries(sources, json.loads(original), today=DAY)]
    assert production_hosts == ["0", "1", "2", "3"]
    pages = [Page(s.url, "", "", "", s, DAY) for s in sources]
    monkeypatch.setattr(quota_audit, "_preflight", lambda root: None)
    # Both the private runner and the scan planner must see this fixture,
    # independently of the developer's local credentials.
    monkeypatch.setattr("research_school_radar.search._api_key", lambda key: "stub" if key == "SERPER_API_KEY" else "")
    monkeypatch.setattr(cli, "_load_sources", lambda _: sources)
    monkeypatch.setattr(cli, "collect_sources", lambda *a, **k: (pages, []))
    monkeypatch.setattr(cli, "collect_linked_opportunity_pages", lambda *a, **k: ([], []))
    monkeypatch.setattr(cli, "collect_api_candidates", lambda *a, **k: ([], []))
    monkeypatch.setattr(cli, "run_discovery_queries", lambda queries: ([], []))

    class Planned(Exception):
        pass

    def stop_before_fetch(*args, **kwargs):
        raise Planned

    monkeypatch.setattr(cli, "discovery_queue", stop_before_fetch)
    with pytest.raises(Planned):
        quota_audit.run_audit(tmp_path, DAY, DAY)
    report = json.loads((files["capture"].parent / f"{DAY}.discovery.json").read_bytes())
    assert report["query_round"] == 14 and report["recent_misses"] == resume(files).misses
    assert report["queries"][:20] == [f"query-{n}" for n in range(20, 40)]
    assert [q.split()[0] for q in report["queries"][20:]] == [f"site:school-{n}.edu" for n in range(4, 8)]
    assert files["production"].read_bytes() == original
    assert resume(files).round_number == 14
