"""Compare source and directory output from completed Summa scans without fetching pages."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import re
import subprocess

from .atomic_io import write_text_atomic
from .site_freshness import latest_full_scan
from .source_history import match_sources, validate_health_ids
from .utils import load_yaml


_METRICS = ("extracted_records", "scanner_records", "public_open_records")


def _count(value) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Missing or invalid per-source record count")
    return value


def _fresh(row):
    return row.get("status") == "healthy" and not row.get("stale_if_error")


def _scan(manifest):
    scan = latest_full_scan(manifest)
    if (not scan or scan.get("healthy") is not True or scan.get("published") is False
            or not scan.get("source_health")):
        raise ValueError("A healthy full scan with per-source observations is required")
    date.fromisoformat(str(scan.get("generated")))
    rows = scan["source_health"]
    if not isinstance(rows, list) or not all(isinstance(row, dict) and row.get("name") for row in rows):
        raise ValueError("Incomplete source history")
    validate_health_ids(rows)
    coverage = scan.get("source_coverage", {})
    if not isinstance(coverage, dict):
        raise ValueError("Missing source coverage")
    observed = [row for row in rows if not row.get("deferred_until")]
    succeeded = sum(map(_fresh, observed))
    expected_counts = {"configured": len(rows), "deferred": len(rows) - len(observed),
                       "attempted": len(observed), "succeeded": succeeded, "failed": len(observed) - succeeded}
    for key, expected in expected_counts.items():
        if _count(coverage.get(key, expected)) != expected:
            raise ValueError(f"Source history disagrees with {key} coverage")
    for row in observed:
        if row.get("last_attempt", scan["generated"]) != scan["generated"]:
            raise ValueError("Unexpected earlier observation in a non-deferred source")
        if row.get("status") not in {"healthy", "failed"}:
            raise ValueError("Incomplete source fetch status")
        for key in _METRICS:
            _count(row.get(key))
    return scan


def _counts(rows):
    """A cached or rechecked record may be public even though the fetch failed."""
    observed = [row for row in rows if not row.get("deferred_until")]
    fresh = [row for row in observed if _fresh(row)]
    producing = [row for row in observed if row.get("extracted_records")]
    empty = [row for row in fresh if not row.get("extracted_records")]
    return {
        "sources": len(rows), "attempted": len(observed), "deferred": len(rows) - len(observed),
        "healthy": len(fresh), "unavailable": len(observed) - len(fresh),
        "healthy_without_extraction": len(empty), "producing_sources": len(producing),
        "sources_with_open_records": sum(bool(row.get("public_open_records")) for row in observed),
        "extracted_records": sum(row.get("extracted_records", 0) for row in observed),
        "scanner_records": sum(row.get("scanner_records", 0) for row in observed),
        "public_open_records": sum(row.get("public_open_records", 0) for row in observed),
        "fresh_public_open_records": sum(row.get("public_open_records", 0) for row in fresh),
        "empty_stages": dict(sorted(Counter(row.get("coverage_stage", "unknown") for row in empty).items())),
        "yield_signals": dict(sorted(Counter(row.get("yield_signal", "unknown") for row in observed).items())),
    }


def _summary(scan):
    rows = scan["source_health"]
    quality = scan.get("quality", {})
    if not isinstance(quality, dict) or not isinstance(quality.get("per_source", {}), dict):
        raise ValueError("Invalid scan quality metrics")
    registered = {row["name"]: row for row in rows}
    other = {}
    for name, metrics in quality.get("per_source", {}).items():
        if not isinstance(metrics, dict):
            raise ValueError("Invalid per-source metrics")
        if name not in registered:
            other[name] = {key: _count(metrics.get(key, 0)) for key in _METRICS}
            continue
        row = registered[name]
        if not row.get("deferred_until") and any(
            key in metrics and _count(metrics[key]) != row[key] for key in _METRICS
        ):
            raise ValueError(f"Source history disagrees with quality metrics for {name}")
    report = {
        "generated": scan["generated"], "registered": _counts(rows),
        "other": other,
    }
    totals = {}
    for key in ("scanner_records", "public_open_records"):
        count = report["registered"][key] + sum(row[key] for row in report["other"].values())
        if _count(quality.get(key, count)) != count:
            raise ValueError(f"Sum of per-source {key} disagrees with the full scan")
        totals[key] = count
    report["totals"] = totals
    return report


def source_impact(current: dict, *, previous: dict | None = None, registry: list[dict] | None = None) -> dict:
    """Compare two complete cohorts, keeping pending registry changes separate."""
    scan = _scan(current)
    report = _summary(scan)
    rows = scan["source_health"]
    if registry is not None:
        validate_health_ids(registry)
        active = [row for row in registry if row.get("enabled", True)]
        matched = len(match_sources(active, rows))
        report["registry"] = {"active": len(active), "matched": matched,
                              "not_in_scan": len(active) - matched, "no_longer_active": len(rows) - matched}
    if previous is not None:
        baseline = _scan(previous)
        if baseline["generated"] > scan["generated"]:
            raise ValueError("Reference scan is newer than the current scan")
        old = baseline["source_health"]
        prior = _summary(baseline)
        matches = match_sources(rows, old)
        prior_names = {row["name"] for row in matches.values()}
        report.update(
            reference=baseline["generated"],
            previous_totals=prior["totals"],
            added=_counts([row for row in rows if row["name"] not in matches]),
            continuing=_counts([row for row in rows if row["name"] in matches]),
            continuing_previous=_counts(list(matches.values())),
            removed=_counts([row for row in old if row["name"] not in prior_names]),
        )
        key = "public_open_records"
        discovery = report["other"].get("discovery", {}).get(key, 0) - prior["other"].get("discovery", {}).get(key, 0)
        net = report["totals"][key] - prior["totals"][key]
        report["open_record_change"] = {
            "added": report["added"][key],
            "continuing": report["continuing"][key] - report["continuing_previous"][key],
            "removed": -report["removed"][key],
            "discovery": discovery,
            "unattributed": net - (report["registered"][key] - prior["registered"][key]) - discovery,
            "net": net,
        }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", type=Path, default=Path("data/latest_scan_manifest.json"))
    reference = parser.add_mutually_exclusive_group()
    reference.add_argument("--previous", type=Path, help="An earlier full-scan manifest")
    reference.add_argument("--previous-commit", help="Full Git object ID of the earlier scan")
    parser.add_argument("--registry", type=Path, default=Path("config/sources.yaml"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output and args.output.resolve() in {p.resolve() for p in (args.current, args.previous, args.registry) if p}:
        parser.error("Choose a report path separate from the input files")
    try:
        current = json.loads(args.current.read_text(encoding="utf-8-sig"))
        previous = json.loads(args.previous.read_text(encoding="utf-8-sig")) if args.previous else None
        if args.previous_commit is not None:
            if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", args.previous_commit):
                parser.error("Expected a full Git object ID")
            previous = json.loads(subprocess.check_output(
                ["git", "show", f"{args.previous_commit}:data/latest_scan_manifest.json"], timeout=20,
            ))
        report = source_impact(current, previous=previous, registry=load_yaml(args.registry)["sources"])
    except (KeyError, OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    result = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        write_text_atomic(args.output, result + "\n")
    print(result)


if __name__ == "__main__":
    main()
