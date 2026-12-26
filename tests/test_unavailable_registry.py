from datetime import date
import json

from research_school_radar import cli, lead_recovery, linked_programme
from research_school_radar.discovery_filter import discovery_url_key
from research_school_radar.models import Page, Source
from research_school_radar.run_date import evaluation_date
from research_school_radar.search import SearchResult


DAY = date(2026, 12, 26)
FAILED = "https://uni.edu/summer-school"
TRACKED = FAILED + "/?utm_source=search"
OTHER = FAILED + "?edition=2027"
INDEX = Source("College", "https://college.edu/", "1", "Europe", "university")
PAGE = Page(INDEX.url, "College", "", "", INDEX, DAY)


def test_failed_entry_is_not_retried_as_a_search_or_registry_link(monkeypatch, tmp_path):
    sites = [INDEX, Source("Unavailable", FAILED, "1", "Europe", "university")]
    sites.extend(Source(f"Other {i}", f"https://other{i}.edu/", "1", "Europe", "university") for i in (1, 2))
    pages = [Page(s.url, s.name, "", "", s, DAY) for s in sites if s.url != FAILED]
    config, data = tmp_path / "config", tmp_path / "data"
    config.mkdir()
    data.mkdir()
    (config / "profile.yaml").write_text("{}", encoding="utf-8")
    (config / "queries.yaml").write_text(json.dumps({
        "queries": {"science": ["test"]},
        "recheck_windows": [{"start": str(DAY), "end": str(DAY), "urls": [FAILED]}],
    }), encoding="utf-8")
    manifest = data / "latest_scan_manifest.json"
    manifest.write_text(json.dumps({"mode": "full", "source_health": [
        {"name": "Unavailable", "consecutive_empty_scans": 12, "status": "healthy"},
    ]}), encoding="utf-8")
    monkeypatch.setattr(cli, "_load_sources", lambda *_: sites)
    monkeypatch.setattr(cli, "collect_sources", lambda *a, **kw: (pages, ["Unavailable: 403 Client Error"]))
    monkeypatch.setattr(cli, "candidate_links", lambda *a, **kw: [TRACKED])
    monkeypatch.setattr(cli, "_fetch_source_with_optional_cache", lambda *a, **kw: calls.append("linked"))
    monkeypatch.setattr(lead_recovery, "recovery_links", lambda *_: [TRACKED])
    monkeypatch.setattr(lead_recovery, "fetch_discovery_page", lambda *a, **kw: calls.append("recovery"))
    calls = []

    def search(queries):
        calls.extend(queries)
        return [SearchResult("Summer school 2027", url, "Application", "test") for url in (TRACKED, OTHER)], []

    def fetch(source):
        calls.append(source.url)
        return Page(source.url, "", "", "", source, DAY)

    monkeypatch.setattr(cli, "run_discovery_queries", search)
    monkeypatch.setattr(cli, "fetch_discovery_page", fetch)
    with evaluation_date(DAY):
        cli.run_scan(config, data, tmp_path / "reports", tmp_path / "site", include_discovery=True,
                     generate_site=False, update_readme_latest=False)
    assert calls == ["test", OTHER]
    report = json.loads((tmp_path / f"reports/{DAY}.discovery.json").read_text(encoding="utf-8"))
    assert [r["outcome"] for r in report["outcomes"]] == ["registry_unavailable", "no_extraction"]
    assert not report["rechecks"] and not report["outcomes"][0]["fetched"]
    scan = json.loads(manifest.read_text(encoding="utf-8"))
    assert scan["source_coverage"]["failed"] == 1
    stats = scan["ai"]["broad_discovery"]
    assert stats["registry_unavailable"] == 1 and not stats["already_known"] and not stats["page_budget_skipped"]


def test_a_refused_supplement_does_not_charge_an_attempt_or_change_the_limit():
    batch = linked_programme.Completion([])
    docs = linked_programme._Documents([PAGE], batch, 1, set(), {discovery_url_key(FAILED)})
    assert docs.obtain(PAGE.url, TRACKED)[1]["outcome"] == "registry_unavailable"
    assert docs.obtain_pdf(PAGE, TRACKED)[1]["outcome"] == "registry_unavailable"
    assert not batch.attempt_log
