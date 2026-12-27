"""Non-publishing scheduled collection when Brave reports a billing limit."""
from __future__ import annotations

import argparse
from datetime import date
from importlib import import_module
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import yaml

from .ai_healthcheck import healthcheck_succeeded, run_healthcheck
from .ai_output_validation import validate_ai_outputs
from .ai_pipeline import _client_config, _load_llm_config
from .atomic_io import write_text_atomic
from .audit_report import build_audit_report, write_audit_report
from .cli import run_scan
from .discovery_history import private_rotation
from .run_date import evaluation_date
from .search import _api_key
from .site_integrity import require_valid_site
from .snapshot_validation import validate_candidate_snapshot
from .utils import ROOT, load_yaml


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _preflight(root: Path) -> None:
    """Check the actual audit configuration only when a new batch is due."""
    print("Checking semantic dependencies and DeepSeek for a new private audit.")
    import_module("sentence_transformers")
    import_module("dotenv")
    config = _client_config(_load_llm_config(root / "config/ai.yaml"))
    if config.provider.lower() != "deepseek" or not healthcheck_succeeded(run_healthcheck(config)):
        raise RuntimeError("DeepSeek health check failed before private audit collection.")


def _seed(root: Path, work: Path) -> None:
    """Resume from published inputs. Never sync audit state back to production."""
    data = work / "data"
    data.mkdir(parents=True, exist_ok=True)
    for name in ("latest_candidates.json", "latest_sources.json", "latest_scan_manifest.json",
                 "opportunities.yml", "overrides.yml", "seen.json"):
        source = root / "data" / name
        if source.is_file():
            shutil.copy2(source, data / name)
        elif name.startswith("latest_"):
            raise FileNotFoundError(source)
        else:
            (data / name).unlink(missing_ok=True)
    day = date.fromisoformat(_read(data / "latest_scan_manifest.json")["generated"])
    report = root / "reports" / f"{day}.discovery.json"
    if report.is_file():
        shutil.copy2(report, work / "reports" / report.name)
    for name in ("http_cache", "ai_cache", "translation_cache"):
        source = root / "data" / name
        if source.is_dir() and not (data / name).exists():
            # HTTP freshness uses mtime. A copy must never rejuvenate stale pages.
            shutil.copytree(source, data / name, copy_function=shutil.copy2, ignore=shutil.ignore_patterns("*.tmp"))


def _collect(root: Path, work: Path, site: Path, day: date) -> dict:
    config = load_yaml(root / "config" / "ai.yaml")
    config.setdefault("follow_up", {})["external_search_enabled"] = False
    config.setdefault("cache", {})["directory"] = "data/ai_cache"
    config.setdefault("translation", {})["cache_directory"] = "translation_cache"
    ai_path = site.parent / "ai.yaml"
    ai_path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    # The scheduler starts this module in a separate process. A missing key
    # would be reloaded from .env by the normal provider routing code.
    prior = os.environ.get("BRAVE_SEARCH_API_KEY")
    try:
        os.environ["BRAVE_SEARCH_API_KEY"] = ""
        discovery = bool(_api_key("SERPER_API_KEY") or _api_key("SERPER_SEARCH_API_KEY"))
        rotation = private_rotation(work, root / "data/latest_scan_manifest.json", today=day) if discovery else None
        with evaluation_date(day):
            run_scan(config_dir=root / "config", data_dir=work / "data", reports_dir=work / "reports",
                     site_dir=site, ai_config=ai_path, update_readme_latest=False,
                     private_search=rotation,
                     include_discovery=discovery, enable_semantic=True, enable_llm_extraction=True)
    finally:
        if prior is None:
            os.environ.pop("BRAVE_SEARCH_API_KEY", None)
        else:
            os.environ["BRAVE_SEARCH_API_KEY"] = prior
    manifest = _read(site / "scan-manifest.json")
    if (manifest.get("generated") != day.isoformat() or manifest.get("healthy") is not True
            or manifest.get("mode") != "full" or _read(site / "candidates.json").get("generated") != day.isoformat()):
        raise ValueError("Missing current, healthy audit outputs")
    baseline = root / "data" / "latest_candidates.json"
    validate_ai_outputs(site, expected_generated=day.isoformat())
    validate_candidate_snapshot(site / "candidates.json", previous_json=baseline)
    require_valid_site(site, require_publish_clean=False)
    report = build_audit_report(site, previous_json=baseline)
    write_audit_report(report, work)
    # Keep the matched inputs for offline discovery_coverage after the temporary
    # site is gone. Mark the manifest so it cannot pass as a production scan.
    manifest.update(mode="quota_audit", published=False)
    manifest["ai"]["refinement_provider"] = "disabled"
    reports = work / "reports"
    write_text_atomic(reports / f"{day}.manifest.json", json.dumps(manifest, ensure_ascii=False))
    shutil.copy2(site / "api" / "opportunities.json", reports / f"{day}.preview.json")
    return {
        "generated": day.isoformat(), "published": False, "mode": "quota_audit",
        "source_coverage": manifest["source_coverage"], "serper_enabled": discovery,
        "discovery": manifest["ai"].get("broad_discovery", {}),
    }


def run_audit(root: Path, day: date, due: date) -> None:
    if due > day:
        raise ValueError("Scheduled date cannot be in the future")
    work = root / "logs" / "quota-audit"
    (work / "reports").mkdir(parents=True, exist_ok=True)
    completed = work / "latest.json"
    if completed.is_file():
        previous = _read(completed)
        if previous.get("mode") == "quota_audit" and due <= date.fromisoformat(previous["generated"]) <= day:
            print(f"Skipping private audit for {due}. Already completed on {previous['generated']}. No new audit requests.")
            return
    # Task Scheduler retries a failed command. Never repeat a paid batch
    # on that same day, even when the first process crashed mid-request.
    attempt = work / "reports" / f"{day}.started"
    if attempt.exists():
        raise RuntimeError(f"Private audit already attempted on {day}. Check its log before retrying.")
    # Dependency and provider outages are retryable. Reserve the day's paid
    # collection only once the strict preflight has passed.
    _preflight(root)
    _seed(root, work)
    attempt.touch(exist_ok=False)
    with TemporaryDirectory(dir=work, prefix="run-") as tmp:
        result = _collect(root, work, Path(tmp) / "site", day)
    write_text_atomic(completed, json.dumps(result, indent=2) + "\n")
    print(f"Validated private audit for {day}. No publication. Summary at {completed}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scan-date", type=date.fromisoformat, required=True)
    parser.add_argument("--due-date", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    run_audit(ROOT, args.scan_date, args.due_date)


if __name__ == "__main__":
    main()
