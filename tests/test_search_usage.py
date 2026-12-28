from datetime import date
import json
from pathlib import Path
import sys

import pytest
import requests
import responses

from research_school_radar import cli, search, search_healthcheck
from research_school_radar.ai_pipeline import _load_follow_up_config
from research_school_radar.audit_report import build_audit_report, render_markdown
from research_school_radar.candidate_io import candidate_to_dict
from research_school_radar.models import Page, Source
from research_school_radar.query_metrics import query_metrics
from research_school_radar.run_date import evaluation_date
from research_school_radar.search_usage import search_session, search_usage
from research_school_radar.utils import load_yaml


@pytest.fixture(autouse=True)
def fake_keys(monkeypatch):
    monkeypatch.setattr(search, "_api_key", lambda name: "private-key")
    monkeypatch.setattr(search.time, "sleep", lambda *_: None)


@responses.activate
def test_preflight_quota_routes_to_serper_and_restores_brave_on_the_next_scan(tmp_path):
    config = tmp_path / "ai.yaml"
    config.write_text("follow_up: {enabled: true, external_search_enabled: true}")
    plan = {"one": "school", "two": "school"}
    responses.add(responses.POST, search.SERPER_ENDPOINT, json={"organic": []})
    with search_session(brave_quota=True) as usage:
        routes = search.primary_routes(plan, ["school"], 1)
        assert set(routes.values()) == {"serper"}
        assert search.run_primary_queries(routes) == ([], [])
        assert search.run_discovery_queries(["resolve"]) == ([], [])
        assert _load_follow_up_config(config).enabled
        assert not _load_follow_up_config(config).external_search_enabled
        # A stale route handed to a lower-level client cannot spend a request.
        assert search.run_refinement_queries(["should not run"])[0] == []
        assert [c.request.url for c in responses.calls] == [search.SERPER_ENDPOINT] * 3
        assert usage.summary()["stopped_http_status"] == {"brave": 402}
    assert set(search.primary_routes(plan, ["school"], 1).values()) == {"serper", "brave"}
    assert _load_follow_up_config(config).external_search_enabled
    assert not search_usage().stopped


@pytest.mark.parametrize("serper", [None, 200, 402])
@responses.activate
def test_quota_still_rechecks_live_official_urls(monkeypatch, tmp_path, serper):
    day = date(2026, 12, 28)
    config = tmp_path / "config"
    data = tmp_path / "data"
    config.mkdir()
    data.mkdir()
    (config / "profile.yaml").write_text("{}")
    (config / "queries.yaml").write_text("queries: {school: [one, two]}\nregional_families: [school]")
    source = Source("University", "https://school.edu/events", "1", "Europe", "university")
    page = Page(source.url, "", "", "", source, day)
    monkeypatch.setattr(cli, "_load_sources", lambda *_: [source])
    monkeypatch.setattr(cli, "collect_sources", lambda *a, **kw: ([page], []))
    if serper is None:
        monkeypatch.setattr(search, "_api_key", lambda key: "private-key" if key == "BRAVE_SEARCH_API_KEY" else "")
    else:
        responses.add(responses.POST, search.SERPER_ENDPOINT, json={"organic": []}, status=serper)
    (data / "latest_scan_manifest.json").write_text(json.dumps({
        "mode": "full", "healthy": True, "generated": "2026-12-27", "ai": {"broad_discovery": {"query_round": 12}},
    }))
    with evaluation_date(day):
        profile = load_yaml(Path("config/profile.yaml"))
        previous = cli.apply_hard_filters(cli.sample_candidate(profile), profile)
        previous.source_layer = "discovery"
        previous.discovery_verified = True
        previous.source_url = "https://another.edu/summer-school"
        (data / "latest_candidates.json").write_text(json.dumps({"opportunities": [candidate_to_dict(previous)]}))
    fetched = []

    def fetch(item):
        fetched.append(item.url)
        return Page(item.url, "", "", "", item, day)

    monkeypatch.setattr(cli, "fetch_discovery_page", fetch)
    monkeypatch.setattr(sys, "argv", [
        "summa", "scan", "--config-dir", str(config), "--data-dir", str(data), "--reports-dir", str(tmp_path / "reports"),
        "--site-dir", str(tmp_path / "site"), "--no-site", "--no-readme-update", "--scan-date", str(day),
        "--include-discovery", "--brave-quota",
    ])
    cli.main()
    assert fetched == [previous.source_url]
    assert [c.request.url for c in responses.calls] == [search.SERPER_ENDPOINT] * {None: 0, 200: 2, 402: 1}[serper]
    manifest = json.loads((data / "latest_scan_manifest.json").read_text(encoding="utf-8"))
    assert manifest["healthy"] is True and manifest["source_coverage"]["succeeded"] == 1
    ai = manifest["ai"]
    assert ai["refinement_provider"] == "disabled" and ai["brave_preflight"] == "quota_exhausted"
    stopped = {"brave": 402, "serper": 402} if serper == 402 else {"brave": 402}
    assert ai["search_usage"]["stopped_http_status"] == stopped
    assert ai["broad_discovery_provider"] == ("none" if serper is None else "serper")
    assert ai["broad_discovery_enabled"] == (serper is not None)
    stats = ai["broad_discovery"]
    assert stats["queries"] == (0 if serper is None else 2)
    assert stats["query_round"] == (12 if serper is None else 13)
    assert stats["rechecks_requested"] == stats["rechecks_fetched"] == 1
    assert stats["rechecks_published"] == 0  # No old approval without current evidence.
    assert not search_usage().stopped


@pytest.mark.parametrize("status", [401, 402, 403, 429])
@responses.activate
def test_stop_only_one_engine_across_discovery_and_follow_up(status, monkeypatch):
    pauses = []
    monkeypatch.setattr(search.time, "sleep", pauses.append)
    responses.add(responses.GET, search.BRAVE_ENDPOINT, json={"web": {"results": [
        {"url": "https://school.edu/a", "title": "Course A"}
    ]}})
    responses.add(responses.GET, search.BRAVE_ENDPOINT, status=status, json={"error": {"message": "billing-id"}})
    responses.add(responses.POST, search.SERPER_ENDPOINT, json={"organic": []})
    with search_session() as run:
        hits, warnings = search.run_primary_queries(dict.fromkeys(["a", "b", "c"], "brave"))
        assert [x.query for x in hits] == ["a"]
        assert "billing-id" not in str(warnings) and "private-key" not in str(warnings)
        assert str(status) in str(warnings)
        assert search.run_discovery_queries(["resolution"]) == ([], [])
        run.phase = "refinement"
        result, errors = search.run_refinement_queries(["private detail request", "second"])
        assert not result and errors and len(responses.calls) == 3
        assert pauses == [search.BRAVE_REQUEST_INTERVAL_SECONDS]
        assert run.execution == {"a": "ok", "b": "failed", "c": "skipped", "resolution": "ok"}
        assert run.summary() == {
            "discovery": {"brave": {"attempted": 2, "failed": 1, "skipped": 1},
                          "serper": {"attempted": 1, "failed": 0, "skipped": 0}},
            "refinement": {"brave": {"attempted": 0, "failed": 0, "skipped": 2}},
            "stopped_http_status": {"brave": status},
        }
    # An earlier rejection cannot substitute for testing the next run.
    assert not search_usage().stopped
    responses.add(responses.GET, search.BRAVE_ENDPOINT, json={"web": {"results": []}})
    assert search.run_refinement_queries(["new scan"]) == ([], [])
    assert len(responses.calls) == 4


@responses.activate
def test_serper_stop_covers_both_depths_and_follow_on_batches():
    responses.add(responses.POST, search.SERPER_ENDPOINT, status=429)
    responses.add(responses.GET, search.BRAVE_ENDPOINT, json={"web": {"results": []}})
    with search_session() as run:
        _, warnings = search.run_primary_queries({"biology": "serper", "site:ac.uk chemistry": "serper",
                                                 "site:edu physics": "brave"})
        assert warnings
        search.run_discovery_queries(["source recovery"])
        search.run_discovery_queries(["resolve"])
        assert len(responses.calls) == 2
        assert run.summary()["discovery"]["serper"] == {"attempted": 1, "failed": 1, "skipped": 3}
        assert run.summary()["discovery"]["brave"]["attempted"] == 1


@responses.activate
def test_brave_fallback_is_one_shared_budget(monkeypatch):
    monkeypatch.setattr(search, "_api_key", lambda name: "key" if name.startswith("BRAVE") else "")
    responses.add(responses.GET, search.BRAVE_ENDPOINT, status=402)
    with search_session() as run:
        search.run_discovery_queries(["a", "b"])
        search.run_discovery_queries(["resolution"])
        assert len(responses.calls) == 1
        assert run.execution == {"a": "failed", "b": "skipped", "resolution": "skipped"}


@responses.activate
def test_transient_or_malformed_response_is_not_an_empty_success():
    responses.add(responses.POST, search.SERPER_ENDPOINT, status=503)
    responses.add(responses.POST, search.SERPER_ENDPOINT, body=requests.Timeout("private-value"))
    responses.add(responses.POST, search.SERPER_ENDPOINT, json={"organic": [None]})
    responses.add(responses.POST, search.SERPER_ENDPOINT, json={"organic": []})
    with search_session() as run:
        queries = ["server failure", "timeout", "malformed", "empty"]
        hits, warnings = search.run_discovery_queries(queries)
        assert not hits and len(warnings) == 3 and "private-value" not in str(warnings)
        assert not run.stopped
        capture = {"queries": queries, "results": [], "query_execution": run.execution}
        metrics = query_metrics(capture, dict.fromkeys(queries, "serper"))["serper"]
        assert metrics["queries"] == 4 and metrics["empty_queries"] == 1
        assert metrics["failed_queries"] == 3 and metrics["skipped_queries"] == 0


@responses.activate
def test_preflight_does_not_forward_a_token_or_accept_an_error_document(monkeypatch):
    monkeypatch.setattr(search_healthcheck, "_api_key", lambda _: "private-key")
    responses.add(responses.GET, search.BRAVE_ENDPOINT, status=302,
                  headers={"Location": "https://other.example/search"})
    responses.add(responses.GET, search.BRAVE_ENDPOINT, json={"error": {"message": "private-value"}})
    for _ in range(2):
        result = search_healthcheck.run_healthcheck("brave")
        assert not result["reachable"] and "private-value" not in str(result)
    assert len(responses.calls) == 2
    assert all(call.request.url.startswith(search.BRAVE_ENDPOINT) for call in responses.calls)


@responses.activate
def test_scan_records_attempts_and_keeps_scheduled_queries_out_of_empty_counts(monkeypatch, tmp_path):
    day = date(2026, 12, 28)
    config = tmp_path / "config"
    config.mkdir()
    (config / "profile.yaml").write_text("{}")
    (config / "queries.yaml").write_text(json.dumps({"queries": {"family": ["first", "second", "third"]}}))
    source = Source("School", "https://school.example.edu/", "1.5", "global", "research_training_provider")
    page = Page(source.url, "School", "School", "<main>School</main>", source, day)
    monkeypatch.setattr(cli, "_load_sources", lambda *_: [source])
    monkeypatch.setattr(cli, "collect_sources", lambda *a, **kw: ([page], []))
    monkeypatch.setattr(cli, "extract_with_programme_evidence", lambda *_: [cli.sample_candidate({})])
    monkeypatch.setattr(cli, "grouped_query_plan", lambda *a, **kw: dict.fromkeys(["first", "second", "third"], "family"))
    monkeypatch.setattr(cli, "recovery_queries", lambda *a, **kw: [])
    responses.add(responses.POST, search.SERPER_ENDPOINT, json={"organic": []})
    responses.add(responses.POST, search.SERPER_ENDPOINT, status=402)
    with evaluation_date(day):
        cli.run_scan(config, tmp_path / "data", tmp_path / "reports", tmp_path / "site",
                     include_discovery=True, generate_site=False, update_readme_latest=False)
    assert len(responses.calls) == 2
    report = json.loads((tmp_path / f"reports/{day}.discovery.json").read_text(encoding="utf-8"))
    metrics = report["family_metrics"]["family"]
    assert metrics["empty_queries"] == metrics["failed_queries"] == metrics["skipped_queries"] == 1
    assert report["provider_metrics"]["serper"] == metrics
    manifest = json.loads((tmp_path / "data/latest_scan_manifest.json").read_text(encoding="utf-8"))
    usage = manifest["ai"]["search_usage"]
    assert usage["discovery"]["serper"] == {"attempted": 2, "failed": 1, "skipped": 1}
    assert "first" not in str(usage) and "private" not in str(usage)
    assert not search_usage().stopped


def test_audit_reports_real_http_requests_separately_from_plans_and_link_traversal(tmp_path):
    manifest = {"ai": {"search_usage": {"refinement": {"brave": {"attempted": 2, "failed": 1, "skipped": 6}},
                                       "stopped_http_status": {"brave": 402}}}}
    extraction = {"metadata": {"follow_up": {"search_queries": 8, "pages_fetched": 14, "search_skipped_budget": 4}}}
    (tmp_path / "scan-manifest.json").write_text(json.dumps(manifest))
    (tmp_path / "ai_extractions.json").write_text(json.dumps(extraction))
    report = build_audit_report(tmp_path)
    assert report["refinement"]["queries"] == 2 and report["refinement"]["planned_queries"] == 8
    md = render_markdown(report)
    assert "| refinement | brave | 2 | 1 | 6 |" in md
    assert "brave stopped for this run after HTTP 402" in md and "query limits (4)" in md
    assert "8 / 14" in md
