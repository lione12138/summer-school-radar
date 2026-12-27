from datetime import date, timedelta
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from research_school_radar import quota_audit as audit
from research_school_radar.ai_pipeline import _load_follow_up_config
from research_school_radar.run_date import current_date
from research_school_radar.search import primary_routes


DAY = date(2026, 12, 28)


@pytest.fixture
def previous(tmp_path):
    data = tmp_path / "data"
    (data / "http_cache").mkdir(parents=True)
    (tmp_path / "reports").mkdir()
    (tmp_path / "config").mkdir()
    (tmp_path / "config/ai.yaml").write_text("follow_up: {external_search_enabled: true}")
    (tmp_path / "reports/2026-12-27.discovery.json").write_text("{}")
    original = data / "http_cache/old.json"
    original.write_text("{}")
    os.utime(original, (1420000000, 1420000000))
    for name in ["latest_scan_manifest", "latest_sources", "latest_candidates", "seen", "review_queue"]:
        (data / f"{name}.json").write_text('{"generated":"2026-12-27"}')
    return tmp_path


def _production_files(root):
    return {p: p.read_bytes() for name in ["data", "reports"] for p in (root / name).rglob("*") if p.is_file()}


@pytest.mark.parametrize("has_serper", [True, False])
def test_no_publication_no_brave_and_no_duplicate_catch_up(monkeypatch, previous, has_serper, capsys):
    work = previous / "logs/quota-audit"
    original = _production_files(previous)
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "private")
    monkeypatch.setenv("SERPER_API_KEY", "test-key" if has_serper else "")
    monkeypatch.setenv("SERPER_SEARCH_API_KEY", "")
    steps = []

    def scan(**args):
        steps.append("collect")
        assert current_date() == DAY
        assert args["include_discovery"] is has_serper
        assert not args["update_readme_latest"] and args["enable_llm_extraction"] and args["enable_semantic"]
        assert not _load_follow_up_config(args["ai_config"]).external_search_enabled
        assert set(primary_routes({"queries": "school"}, ["school"], 1).values()) == (
            {"serper"} if has_serper else {"unavailable"})
        assert args["data_dir"] == work / "data" and args["reports_dir"] == work / "reports"
        assert (args["data_dir"] / "http_cache/old.json").stat().st_mtime == 1420000000
        assert (work / "reports/2026-12-27.discovery.json").exists()
        site = args["site_dir"]
        assert site.is_relative_to(work)
        site.mkdir()
        (site / "api").mkdir()
        (site / "api/opportunities.json").write_text('{"opportunities":[]}')
        manifest = {"generated": DAY.isoformat(), "mode": "full", "healthy": True,
                    "ai": {}, "source_coverage": {"succeeded": 571}}
        (site / "scan-manifest.json").write_text(json.dumps(manifest))
        (site / "candidates.json").write_text(json.dumps({"generated": DAY.isoformat()}))
        for path in ["latest_scan_manifest.json", "review_queue.json", "seen.json"]:
            (args["data_dir"] / path).write_text("private")

    monkeypatch.setattr(audit, "_preflight", lambda root: steps.append("preflight"))
    monkeypatch.setattr(audit, "run_scan", scan)
    monkeypatch.setattr(audit, "validate_ai_outputs", lambda *a, **kw: steps.append("ai"))
    monkeypatch.setattr(audit, "validate_candidate_snapshot", lambda *a, **kw: steps.append("snapshot"))
    monkeypatch.setattr(audit, "require_valid_site", lambda *a, **kw: steps.append("integrity"))
    monkeypatch.setattr(audit, "build_audit_report", lambda *a, **kw: {})
    monkeypatch.setattr(audit, "write_audit_report", lambda *a: steps.append("report"))
    audit.run_audit(previous, DAY, DAY)
    assert "Validated private audit" in capsys.readouterr().out
    audit.run_audit(previous, DAY, DAY)
    audit.run_audit(previous, DAY + timedelta(days=1), DAY)
    assert capsys.readouterr().out.count("Skipping private audit") == 2
    assert steps == ["preflight", "collect", "ai", "snapshot", "integrity", "report"]
    assert _production_files(previous) == original
    assert os.environ["BRAVE_SEARCH_API_KEY"] == "private"
    assert not any(work.glob("run-*"))
    summary = json.loads((work / "latest.json").read_text())
    assert summary["published"] is False and summary["serper_enabled"] is has_serper
    manifest = json.loads((work / f"reports/{DAY}.manifest.json").read_text())
    assert manifest["mode"] == "quota_audit" and manifest["published"] is False
    assert manifest["ai"]["refinement_provider"] == "disabled"
    assert (work / f"reports/{DAY}.preview.json").is_file()


def test_failed_run_never_advances_completion_or_repeats_requests_on_retry(monkeypatch, previous):
    original = _production_files(previous)
    work = previous / "logs/quota-audit"
    work.mkdir(parents=True)
    old = '{"generated":"2026-12-25","mode":"quota_audit"}'
    (work / "latest.json").write_text(old)
    calls = []

    def incomplete(**args):
        calls.append(current_date())
        site = Path(args["site_dir"])
        site.mkdir()
        (site / "scan-manifest.json").write_text(old)

    checks = []
    monkeypatch.setattr(audit, "_preflight", lambda root: checks.append(root))
    monkeypatch.setattr(audit, "run_scan", incomplete)
    with pytest.raises(ValueError, match="healthy audit"):
        audit.run_audit(previous, DAY, DAY)
    with pytest.raises(RuntimeError, match="already attempted"):
        audit.run_audit(previous, DAY, DAY)
    with pytest.raises(ValueError, match="healthy audit"):
        audit.run_audit(previous, DAY + timedelta(days=1), DAY)
    assert calls == [DAY, DAY + timedelta(days=1)]
    assert checks == [previous, previous]
    assert (work / "latest.json").read_text() == old
    assert _production_files(previous) == original


@pytest.mark.parametrize("result", [
    {"reachable": False, "tiny_json_ok": True},
    {"reachable": True, "tiny_json_ok": False},
])
def test_private_batch_requires_strict_deepseek_check_before_reserving_day(monkeypatch, previous, result):
    work = previous / "logs/quota-audit"
    checks = []
    monkeypatch.setattr(audit, "import_module", checks.append)
    monkeypatch.setattr(audit, "_load_llm_config", lambda path: checks.append(path))
    monkeypatch.setattr(audit, "_client_config", lambda config: SimpleNamespace(provider="deepseek"))
    monkeypatch.setattr(audit, "run_healthcheck", lambda config: result)
    monkeypatch.setattr(audit, "run_scan", lambda **kw: pytest.fail("no collection before strict preflight"))
    with pytest.raises(RuntimeError, match="DeepSeek health check failed"):
        audit.run_audit(previous, DAY, DAY)
    assert checks == ["sentence_transformers", "dotenv", previous / "config/ai.yaml"]
    assert not (work / "reports" / f"{DAY}.started").exists()
    assert not (work / "latest.json").exists()
    assert not (work / "data").exists()
