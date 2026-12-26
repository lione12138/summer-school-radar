import json
import sys
from datetime import date

import pytest

from research_school_radar import api_sources, cli, collect
from research_school_radar.http_cache import CachedHttpResponse
from research_school_radar.models import Page, Source
from research_school_radar.run_date import current_date, evaluation_date
from research_school_radar.scan_health import ScanHealthError
from research_school_radar.site_sources_page import _extraction_label


@pytest.mark.parametrize("fresh", [4, 5])
def test_fallback_pages_and_collectors_never_count_as_fresh(tmp_path, monkeypatch, fresh):
    def source(name, collector=""):
        return Source(name, f"https://example.org/{name}", "1", "global", "listing", collector=collector)

    sources = [source("stale"), source("stale-api", "api"), source("live-api", "live")]
    sources.extend(source(str(i)) for i in range(fresh - 1))

    def response(url, **kwargs):
        if url.endswith("/stale"):
            # Even a fresh redirect destination cannot revalidate the listing.
            text = '<meta http-equiv="refresh" content="0;url=/details">'
            return CachedHttpResponse(url, url, 200, text, {}, from_cache=True, stale_if_error=True)
        return CachedHttpResponse(url, url, 200, "<title>Training calendar</title>", {}, from_cache=True)

    def stale_collector(profile, cache):
        url = sources[1].url
        cache.store_response(url, response(url))
        assert cache.response_on_error(url, reason="timeout") is not None
        return [], []

    monkeypatch.setattr(cli, "_load_sources", lambda path: sources)
    monkeypatch.setattr(collect, "get_with_cache", response)
    monkeypatch.setattr(cli, "collect_linked_opportunity_pages", lambda *a, **kw: ([], []))
    monkeypatch.setitem(api_sources._COLLECTORS, "api", stale_collector)
    monkeypatch.setitem(api_sources._COLLECTORS, "live", lambda profile, cache: ([], []))
    (tmp_path / "profile.yaml").write_text("{}\n", encoding="utf-8")
    manifest_path = tmp_path / "latest_scan_manifest.json"
    prior = {"mode": "full", "source_health": [
        {"name": s.name, "last_success": "2026-01-22", "consecutive_failures": 4} for s in sources
    ]}
    manifest_path.write_text(json.dumps(prior), encoding="utf-8")

    def scan():
        cli.run_scan(tmp_path, tmp_path, tmp_path / "reports", tmp_path / "site",
                     generate_site=False, update_readme_latest=False)

    if fresh == 4:
        with pytest.raises(ScanHealthError, match="4/6"):
            scan()
        assert json.loads(manifest_path.read_text(encoding="utf-8")) == prior
        return
    scan()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["source_coverage"]["succeeded"] == 5
    health = {r["name"]: r for r in manifest["source_health"]}
    for name in ("stale", "stale-api"):
        assert health[name]["status"] == "failed"
        assert health[name]["stale_if_error"] is True
        assert health[name]["last_success"] == "2026-01-22"
        assert health[name]["consecutive_failures"] == 5
        assert health[name]["coverage_stage"] == "stale_if_error"
        assert "缓存" in _extraction_label("failed", health[name])
    assert health["live-api"]["consecutive_failures"] == 0
    assert manifest["quality"]["observed_day_streaks"] == {
        "1": {"scanned": 7, "failed": 2, "stale_if_error": 2, "no_fallback": 0, "empty": 5}
    }


def test_offline_sample_defaults_are_separate_from_scan_and_explicit_paths_win(tmp_path, monkeypatch):
    runs = []
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "run_scan", lambda **kwargs: runs.append(kwargs))
    for flags in ([], ["--offline-sample"], ["--offline-sample", "--data-dir", str(tmp_path / "custom")]):
        monkeypatch.setattr(sys, "argv", ["summa", "scan", *flags])
        cli.main()
    for key in ("data", "reports", "site"):
        assert runs[0][key + "_dir"] == tmp_path / key
        assert runs[1][key + "_dir"] == tmp_path / "logs" / "offline-sample" / key
    assert runs[2]["data_dir"] == tmp_path / "custom"
    assert runs[2]["site_dir"] == runs[1]["site_dir"]
    assert runs[1]["config_dir"] == tmp_path / "config"


def test_scan_date_reaches_linked_workers_and_resets_on_exit(monkeypatch):
    day, next_day = date(2026, 12, 31), date(2027, 1, 1)
    source = Source("Training", "https://example.edu/", "1", "global", "listing")
    index = Page(source.url, "", "", "", source, day)
    links = [source.url + slug for slug in ("winter", "summer")]
    monkeypatch.setattr(cli, "candidate_links", lambda *_a, **_kw: links)
    monkeypatch.setattr(cli, "looks_like_opportunity_page", lambda _: True)
    monkeypatch.setattr(cli, "fetch_source", lambda s: Page(s.url, "", "", "", s, current_date()))

    def scan(**kwargs):
        assert current_date() == day
        pages, errors = cli.collect_linked_opportunity_pages([index], 2, max_workers=2)
        assert not errors and [p.fetched_at for p in pages] == [day, day]

    monkeypatch.setattr(cli, "run_scan", scan)
    monkeypatch.setattr(sys, "argv", ["summa", "scan", "--scan-date", day.isoformat()])
    with evaluation_date(next_day):
        cli.main()
        assert current_date() == next_day
