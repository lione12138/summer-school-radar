from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Mapping

from .run_date import current_date
from .atomic_io import write_text_atomic
from .discovery_benchmark import REFERENCE_SETS, public_sample, score_capture
from .query_metrics import contribution_summary
from .scan_health import _latest_full_scan
from .scan_quality import PERSISTENT_FAILURE_THRESHOLD
from .source_day_streaks import DAY_METRICS, day_streak_totals, persistent_failures, stage_totals
from .utils import ROOT


UNKNOWN_VALUES = {"", "unknown", "none", "null", "n/a", "not stated"}
CRITICAL_FIELDS = (
    "application_deadline",
    "fee",
    "funding",
    "application_url",
    "start_date",
    "end_date",
    "location",
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize a non-publishing Summa AI search audit.")
    parser.add_argument("--site-dir", type=Path, default=ROOT / "site")
    parser.add_argument("--previous-json", type=Path, default=ROOT / "data" / "latest_candidates.json")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "audit")
    args = parser.parse_args()

    report = build_audit_report(args.site_dir, previous_json=args.previous_json)
    json_path, markdown_path = write_audit_report(report, args.output_dir)
    print(f"Wrote search audit JSON: {json_path}")
    print(f"Wrote search audit Markdown: {markdown_path}")


def build_audit_report(site_dir: Path, *, previous_json: Path | None = None) -> dict[str, Any]:
    missing: list[str] = []
    manifest = _read_object(site_dir / "scan-manifest.json", missing)
    candidates = _read_object(site_dir / "candidates.json", missing)
    semantic = _read_object(site_dir / "semantic_chunks.json", missing)
    extractions = _read_object(site_dir / "ai_extractions.json", missing)
    record_audit = _read_object(site_dir / "record-audit.json", missing)
    translation = _read_object(site_dir / "translation-status.json", missing)
    previous = _read_object(previous_json, missing, required=False) if previous_json else {}

    display_items = _items(candidates, "opportunities")
    scanner_items = _items(candidates, "scanner_opportunities") or display_items
    previous_scanner = _items(previous, "scanner_opportunities") or _items(previous, "opportunities")
    semantic_items = _items(semantic)
    ai_items = _items(extractions)
    record_audit_items = _items(record_audit)
    validation_warnings = Counter(
        _warning_type(str(warning))
        for item in ai_items
        for warning in _as_list(item.get("validation_warnings"))
    )
    confidence = Counter(str(item.get("validated_confidence") or "unknown") for item in ai_items)
    field_completion = {
        field: sum(_known_field(_extraction(item).get(field)) for item in ai_items)
        for field in CRITICAL_FIELDS
    }
    unique_semantic_pages = {
        str(item.get("page_url")) for item in semantic_items if item.get("page_url")
    }
    manifest_ai = manifest.get("ai", {}) if isinstance(manifest.get("ai"), dict) else {}
    source_scan = _latest_full_scan(manifest) or manifest
    health = _as_list(source_scan.get("source_health"))
    follow_up = _nested_mapping(extractions, "metadata", "follow_up")
    usage = _mapping(manifest_ai.get("search_usage"))
    refinement_requests = _nested_mapping(usage, "refinement", "brave")
    page_prefilter = _nested_mapping(extractions, "metadata", "page_prefilter")
    retrieval = _mapping(semantic.get("metadata"))
    field_gains = _follow_up_field_gains(ai_items)
    retention_ratio = (
        round(len(scanner_items) / len(previous_scanner), 4) if previous_scanner else None
    )
    report: dict[str, Any] = {
        "schema_version": 1,
        "generated": manifest.get("generated") or current_date(date.today).isoformat(),
        "missing_artifacts": sorted(set(missing)),
        "source_scan": {
            "generated": source_scan.get("generated"),
            "healthy": bool(source_scan.get("healthy")),
            "coverage": _mapping(source_scan.get("source_coverage")),
            "stages": stage_totals(_nested_mapping(source_scan, "quality", "coverage_stages")),
            "observed_day_streaks": day_streak_totals(health, source_scan.get("generated")),
            "persistent_failures": persistent_failures(
                health, source_scan.get("generated"), minimum_runs=PERSISTENT_FAILURE_THRESHOLD,
            ),
            "failed_sources": sum(
                1
                for item in health
                if isinstance(item, dict) and item.get("status") == "failed" and not item.get("deferred_until")
            ),
        },
        "search_usage": usage,
        "discovery": {
            "enabled": bool(manifest_ai.get("broad_discovery_enabled")),
            "provider": manifest_ai.get("broad_discovery_provider", "serper"),
            **(
                manifest_ai.get("broad_discovery", {})
                if isinstance(manifest_ai.get("broad_discovery"), dict)
                else {}
            ),
        },
        "candidates": {
            "display": len(display_items),
            "scanner": len(scanner_items),
            "previous_scanner": len(previous_scanner),
            "retention_ratio": retention_ratio,
            "fully_qualified": sum(
                not _as_list(item.get("failed_hard_conditions"))
                and not _as_list(item.get("failed_recommendation_conditions"))
                for item in scanner_items
            ),
            "multi_session": sum(bool(_as_list(item.get("sessions"))) for item in scanner_items),
        },
        "semantic": {
            "chunks": len(semantic_items),
            "pages": len(unique_semantic_pages),
            "warnings": len(_as_list(semantic.get("warnings"))),
        },
        "retrieval": {name: retrieval[name] for name in (
            "pages_considered", "early_rejections", "pages_without_blocks", "pre_cap_filter",
            "pages_recomputed", "pages_selected",
        ) if name in retrieval},
        "deepseek": {
            "provider": extractions.get("provider"),
            "model": extractions.get("model"),
            "items": len(ai_items),
            "sidecar_warnings": len(_as_list(extractions.get("warnings"))),
            "validation_warnings": dict(sorted(validation_warnings.items())),
            "confidence": dict(sorted(confidence.items())),
            "critical_field_completion": field_completion,
            "page_prefilter": page_prefilter,
        },
        "refinement": {
            "provider": follow_up.get("search_provider", "brave") if follow_up.get("external_search_enabled", True) else "disabled",
            "enabled": bool(follow_up.get("enabled")),
            "queries": int(refinement_requests.get("attempted", follow_up.get("search_queries")) or 0),
            "planned_queries": int(follow_up.get("search_queries") or 0),
            **{key: follow_up[key] for key in (
                "search_queries_considered", "search_skipped_capacity", "search_skipped_budget",
                "search_skipped_ambiguous", "max_total_search_queries", "page_attempts", "missing_parent_pages",
            ) if key in follow_up},
            "pages_fetched": int(follow_up.get("pages_fetched") or 0),
            "opportunities_considered": int(follow_up.get("opportunities_considered") or 0),
            "opportunities_reprocessed": int(follow_up.get("opportunities_reprocessed") or 0),
            "fields_gained": sum(field_gains.values()),
            "field_gains": field_gains,
        },
        "record_audit": {
            "provider": record_audit.get("provider"),
            "model": record_audit.get("model"),
            "requested": int(record_audit.get("requested_records") or 0),
            "audited": int(record_audit.get("audited_records") or 0),
            "rejected": int(record_audit.get("rejected_records") or 0),
            "cache_hits": int(record_audit.get("cache_hits") or 0),
            "issues": sum(len(_as_list(item.get("issues"))) for item in record_audit_items),
            "warnings": len(_as_list(record_audit.get("warnings"))),
        },
        "translation": {
            "enabled": bool(translation.get("enabled")),
            "provider": translation.get("provider"),
            "translated": int(translation.get("translated") or 0),
            "cache_hits": int(translation.get("cache_hits") or 0),
            "warnings": len(_as_list(translation.get("warnings"))),
        },
    }
    report["review_signals"] = {
        "complete_artifacts": not missing,
        "source_coverage_healthy": bool(source_scan.get("healthy")),
        "semantic_output_present": bool(semantic_items),
        "deepseek_output_present": bool(ai_items),
        "record_audit_complete": (
            int(record_audit.get("requested_records") or 0)
            == int(
                record_audit.get("audited_records")
                if record_audit.get("audited_records") is not None
                else -1
            )
            == len(record_audit_items)
            and not _as_list(record_audit.get("warnings"))
        ),
        "retention_above_floor": retention_ratio is None or retention_ratio >= 0.35,
        "translation_has_no_warnings": not _as_list(translation.get("warnings")),
    }
    # Measure only the calls still open on the scan day. Preserve their count
    # even when the capture is unavailable and no recall can be reported.
    scan_date = manifest.get("generated")
    discovery = report["discovery"]
    if discovery.get("enabled") and scan_date:
        capture_path = site_dir.parent / "reports" / f"{scan_date}.discovery.json"
        capture = _read_object(capture_path, [], required=False)
        # A retry can leave a same-day report next to an older snapshot.
        # Group statistics remain useful even after the recall samples expire.
        if (capture.get("generated") == scan_date and discovery.get("query_round") is not None
                and capture.get("query_round") == discovery.get("query_round")
                and isinstance(capture.get("results"), list)
                and len(capture["results"]) == discovery.get("results")
                and isinstance(capture.get("family_metrics"), dict)):
            report["family_metrics"] = capture["family_metrics"]
            if isinstance(capture.get("provider_metrics"), dict):
                report["provider_metrics"] = capture["provider_metrics"]
            if contribution := contribution_summary([capture]):
                report["provider_contribution"] = contribution
                if rotation := provider_rotation(capture_path.parent, capture):
                    report["provider_rotation"] = rotation
        for key, (_, reference) in REFERENCE_SETS.items():
            sample = score_capture(capture, scan_date=scan_date, discovery=discovery, reference=reference)
            report[key + "_status"] = sample["status"]
            if sample["status"] == "ok":
                report[key] = sample
            elif "sample_size" in sample:
                report[key + "_window"] = public_sample(sample)
    return report


def provider_rotation(folder: Path, current: dict) -> dict | None:
    """Follow exactly three prior snapshot dates. Skip broken or repeated rounds."""
    captures = [current]
    for _ in range(3):
        newest = captures[0]
        prior = _mapping(newest.get("provider_contribution")).get("prior_date")
        try:
            day = date.fromisoformat(prior).isoformat()
        except (ValueError, TypeError):
            return None
        previous = _read_object(folder / f"{day}.discovery.json", [], required=False)
        if (previous.get("generated") != day or day >= newest["generated"]
                or not isinstance(newest.get("query_round"), int)
                or previous.get("query_round") != newest["query_round"] - 1):
            return None
        captures.insert(0, previous)
    return contribution_summary(captures)


def log_provider_counts(folder: Path, capture: dict) -> None:
    """Scheduled scans log aggregate counts only. Unknown baselines stay unknown."""
    current = contribution_summary([capture])
    if not current:
        return
    for window, summary in (("scan", current), ("four_scans", provider_rotation(folder, capture))):
        if summary:
            print(f"Discovery eligible editions ({window}) {json.dumps(summary, sort_keys=True)}")


def write_audit_report(report: Mapping[str, Any], output_dir: Path) -> tuple[Path, Path]:
    json_path = output_dir / "search-audit.json"
    markdown_path = output_dir / "search-audit.md"
    write_text_atomic(json_path, json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    write_text_atomic(markdown_path, render_markdown(report) + "\n")
    return json_path, markdown_path


def render_markdown(report: Mapping[str, Any]) -> str:
    source = _mapping(report.get("source_scan"))
    coverage = _mapping(source.get("coverage"))
    discovery = _mapping(report.get("discovery"))
    provider = str(discovery.get("provider") or "none").title()
    candidates = _mapping(report.get("candidates"))
    semantic = _mapping(report.get("semantic"))
    retrieval = _mapping(report.get("retrieval"))
    before_cap = _mapping(retrieval.get("pre_cap_filter"))
    deepseek = _mapping(report.get("deepseek"))
    refinement = _mapping(report.get("refinement"))
    record_audit = _mapping(report.get("record_audit"))
    translation = _mapping(report.get("translation"))
    signals = _mapping(report.get("review_signals"))
    lines = [
        "# Summa Search Audit",
        "",
        f"Generated: {report.get('generated', '')}",
        "",
        "## Pipeline Summary",
        "",
        "| Stage | Metric | Value |",
        "|---|---|---:|",
        f"| Sources | Success | {coverage.get('succeeded', 0)}/{coverage.get('attempted', 0)} |",
        f"| Sources | Deferred after persistent HTTP 403 | {coverage.get('deferred', 0)} |",
        f"| {provider} | Search queries | {discovery.get('queries', 0)} |",
        f"| {provider} | Official resolution queries | {discovery.get('official_resolution_queries', 0)} |",
        f"| {provider} | Results / unique | {discovery.get('results', 0)} / {discovery.get('unique_results', 0)} |",
        f"| {provider} | Prefilter passed / rejected | {discovery.get('prefilter_passed', discovery.get('results_accepted', 0))} / {discovery.get('results_rejected', 0)} |",
        f"| {provider} | Pages fetched | {discovery.get('pages_fetched', 0)} |",
        f"| Prior open calls | Rechecks attempted / fetched / publishable | {discovery.get('rechecks_requested', 0)} / {discovery.get('rechecks_fetched', 0)} / {discovery.get('rechecks_published', 0)} |",
        f"| {provider} | Extracted / qualified | {discovery.get('candidates_extracted', 0)} / {discovery.get('candidates_fully_qualified', 0)} |",
        f"| Candidates | Scanner / previous | {candidates.get('scanner', 0)} / {candidates.get('previous_scanner', 0)} |",
        f"| Retrieval | Input pages / no qualifying block | {retrieval.get('pages_considered', '—')} / {retrieval.get('pages_without_blocks', '—')} |",
        f"| Retrieval | Ranked pages / eligible before caps | {before_cap.get('pages_before', '—')} / {before_cap.get('pages_after', '—')} |",
        f"| Semantic | Pages / chunks | {semantic.get('pages', 0)} / {semantic.get('chunks', 0)} |",
        f"| DeepSeek | Items | {deepseek.get('items', 0)} |",
        f"| DeepSeek | Pages before / after prefilter | {_mapping(deepseek.get('page_prefilter')).get('pages_before', 0)} / {_mapping(deepseek.get('page_prefilter')).get('pages_after', 0)} |",
        f"| Follow-up | Planned searches / pages fetched from all routes | {refinement.get('planned_queries', 0)} / {refinement.get('pages_fetched', 0)} |",
        f"| Follow-up | Reprocessed opportunities | {refinement.get('opportunities_reprocessed', 0)} |",
        f"| Follow-up | Previously missing fields resolved | {refinement.get('fields_gained', 0)} |",
        f"| Record audit | Audited / requested | {record_audit.get('audited', 0)} / {record_audit.get('requested', 0)} |",
        f"| Record audit | Issues / publication gates | {record_audit.get('issues', 0)} / {record_audit.get('rejected', 0)} |",
        f"| Translation | New / cache hits / warnings | {translation.get('translated', 0)} / {translation.get('cache_hits', 0)} / {translation.get('warnings', 0)} |",
        "",
        "## Review Signals",
        "",
    ]
    lines.extend(f"- {key}: {'PASS' if value else 'FAIL'}" for key, value in signals.items())
    if usage := _mapping(report.get("search_usage")):
        lines.extend([
            "", "## Search requests", "",
            "Attempts include failed requests. Skipped queries used no request. Preflight checks are separate.",
            "", "| Stage | Provider | Attempted | Failed | Skipped |",
            "|---|---|---:|---:|---:|",
        ])
        for stage in ("discovery", "refinement"):
            for engine, stats in _mapping(usage.get(stage)).items():
                lines.append(f"| {stage} | {engine} | {stats['attempted']} | {stats['failed']} | {stats['skipped']} |")
        for engine, status in _mapping(usage.get("stopped_http_status")).items():
            lines.append(f"\n{engine} stopped for this run after HTTP {status}.")
        if "search_skipped_budget" in refinement:
            lines.extend(["", f"Follow-up searches dropped before dispatch because of page limits "
                          f"({refinement.get('search_skipped_capacity', 0)}), ambiguous ownership "
                          f"({refinement.get('search_skipped_ambiguous', 0)}) or query limits "
                          f"({refinement['search_skipped_budget']})."])
    if source.get("stages"):
        lines.extend(["", "## Source outcomes", ""])
        lines.extend(f"- {stage} · {count}" for stage, count in source["stages"].items())
    if streaks := source.get("observed_day_streaks"):
        lines.extend([
            "", "## Consecutive full-scan days", "",
            "Each source counts once per observed date, using the last attempt. "
            "No live fetch includes both fallback and outright failures. Each column tracks its own streak.",
            "", "| Days | Sources observed | No live fetch | Stale fallback | No fallback | Live with zero extractions |",
            "|---:|---:|---:|---:|---:|---:|",
        ])
        for days, counts in streaks.items():
            lines.append(f"| {days}+ | " + " | ".join(str(counts[key]) for key in DAY_METRICS) + " |")
    failures = source.get("persistent_failures", {})
    if groups := failures.get("groups"):
        lines.extend([
            "", "## Persistent source failures", "",
            f"Grouped by latest reason after {failures['minimum_runs']} or more consecutive failed runs. "
            "Days count observed full-scan dates without live success across all reasons. "
            "A dated legacy snapshot confirms one day. A dash indicates missing history.",
        ])
        for key, group in groups.items():
            rows = group["sources"]
            heading = key.upper() if key == "tls" else key.title()
            lines.extend([
                "", f"### {heading} ({len(rows)})", "", group["action"], "",
                "| Source | Latest reason | Failed days | Failed runs | Last live success |",
                "|---|---|---:|---:|---|",
            ])
            for row in rows:
                lines.append(f"| {row['name']} | {row['stage']} | {row['failed_days'] or '—'} "
                             f"| {row['consecutive_failures']} | {row['last_success'] or '—'} |")
    for key, dimension in (("family_metrics", "query family"), ("provider_metrics", "provider")):
        if not report.get(key):
            continue
        tracked = any(isinstance(row, dict) and "failed_queries" in row for row in report[key].values())
        lines.extend([
            "", f"## Search by {dimension}", "",
            "Each URL is credited once. Followed links count under the originating query. "
            "Rechecks are separate. " + ("Only successful queries can be empty." if tracked else
                                        "An empty query has no recorded results and may have failed."),
            "", f"| {dimension.split()[-1].title()} | Planned | Empty | URLs | Accepted | Selected | Fetched | Extracted | Audited | Publishable |"
            + (" Failed | Skipped |" if tracked else ""),
            "|---|" + "---:|" * (11 if tracked else 9),
        ])
        columns = ("queries", "empty_queries", "results", "accepted", "selected", "fetched",
                   "extracted", "audited", "published")
        if tracked:
            columns += ("failed_queries", "skipped_queries")
        for family, metrics in report[key].items():
            if isinstance(metrics, dict):
                cells = [str(metrics[k]) if metrics.get(k) is not None else "—" for k in columns]
                lines.append(f"| {family} | " + " | ".join(cells) + " |")
    def value(item, key):
        return str(item[key]) if item.get(key) is not None else "—"

    for key, span in (("provider_contribution", "this scan"), ("provider_rotation", "over four scans")):
        if not (contribution := report.get(key)):
            continue
        lines.extend([
            "", f"## Eligible search editions {span}", "",
            "New means absent from the prior eligible snapshots before the first qualifying search hit in this window. "
            "Rechecks are excluded. "
            "Only observed providers are shown. Shared hits appear under each provider and once in the total. "
            "Different queries and budgets limit comparisons.",
            "",
            f"Eligible {contribution['eligible']} · Previously eligible {value(contribution, 'known')} "
            f"· New {value(contribution, 'new')} · New via multiple providers {value(contribution, 'shared_new')}",
            "", "| Provider | Eligible | New | New via this provider alone |", "|---|---:|---:|---:|",
        ])
        for name, item in contribution["providers"].items():
            lines.append(f"| {name} | {item['eligible']} | {value(item, 'new')} | {value(item, 'exclusive_new')} |")
    for key, (label, _) in REFERENCE_SETS.items():
        sample = report.get(key)
        if sample:
            lines.extend(["", f"## {label} recall (reference checked {sample['as_of']})", ""])
        elif report.get(key + "_status"):
            lines.extend(["", f"{label} recall unavailable ({report[key + '_status']})."])
        window = sample or report.get(key + "_window")
        if window and "reference_size" in window and window.get("status") != "not_yet_valid":
            lines.append(f"Open calls on {window['scan_date']} · {window['sample_size']} of {window['reference_size']}"
                         f" · {window['excluded_expired']} expired")
            if window["sample_size"]:
                lines.append(f"The denominator stays the same through {window['valid_until']}.")
        if sample:
            lines.extend(["Counts refer to distinct reference editions. Linked pages may add hits after search.", ""])
            lines.extend(f"- {stage} · {value}/{sample['sample_size']}" for stage, value in sample["hits"].items()
                         if value is not None)
    lines.extend(["", f"## {provider} Prefilter Rejections", ""])
    discovery_rejections = {
        key.removeprefix("rejected_"): value
        for key, value in discovery.items()
        if key.startswith("rejected_")
    }
    lines.extend(
        (f"- {key}: {value}" for key, value in discovery_rejections.items())
        if discovery_rejections
        else ["- None"]
    )
    lines.extend(["", "## DeepSeek Page Prefilter Rejections", ""])
    page_rejections = _mapping(_mapping(deepseek.get("page_prefilter")).get("rejected"))
    lines.extend(
        (f"- {key}: {value}" for key, value in page_rejections.items())
        if page_rejections
        else ["- None"]
    )
    lines.extend(["", "## DeepSeek Critical Field Completion", "", "| Field | Resolved |", "|---|---:|"])
    for field, count in _mapping(deepseek.get("critical_field_completion")).items():
        lines.append(f"| {field} | {count} |")
    lines.extend(["", "## Follow-up field gains", "", "| Field | Newly resolved |", "|---|---:|"])
    for field, count in _mapping(refinement.get("field_gains")).items():
        lines.append(f"| {field} | {count} |")
    lines.extend(["", "## Validation Warnings", ""])
    warnings = _mapping(deepseek.get("validation_warnings"))
    if warnings:
        lines.extend(f"- {key}: {value}" for key, value in warnings.items())
    else:
        lines.append("- None")
    missing = _as_list(report.get("missing_artifacts"))
    if missing:
        lines.extend(["", "## Missing Artifacts", ""])
        lines.extend(f"- {item}" for item in missing)
    return "\n".join(lines)


def _read_object(path: Path | None, missing: list[str], *, required: bool = True) -> dict[str, Any]:
    if path is None or not path.is_file():
        if required and path is not None:
            missing.append(path.name)
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        if required:
            missing.append(path.name)
        return {}
    return value if isinstance(value, dict) else {}


def _items(payload: Mapping[str, Any], key: str = "items") -> list[dict[str, Any]]:
    value = payload.get(key, [])
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _nested_mapping(payload: Mapping[str, Any], *keys: str) -> dict[str, Any]:
    value: Any = payload
    for key in keys:
        if not isinstance(value, Mapping):
            return {}
        value = value.get(key)
    return _mapping(value)


def _warning_type(warning: str) -> str:
    return warning.split(":", 1)[0].strip() or "unknown_warning"


def _extraction(item: Mapping[str, Any]) -> dict[str, Any]:
    return _mapping(item.get("llm_extraction"))


def _known_field(value: Any) -> bool:
    if isinstance(value, Mapping):
        value = value.get("value")
    if value is None:
        return False
    if isinstance(value, (list, dict)):
        return bool(value)
    return str(value).strip().lower() not in UNKNOWN_VALUES


def _follow_up_field_gains(items: list[dict[str, Any]]) -> dict[str, int]:
    gains = {field: 0 for field in CRITICAL_FIELDS}
    for item in items:
        follow_up = _mapping(item.get("follow_up"))
        if not follow_up.get("re_extracted"):
            continue
        missing_before = {str(value) for value in _as_list(follow_up.get("missing_fields_before"))}
        extraction = _extraction(item)
        for field in CRITICAL_FIELDS:
            if field in missing_before and _known_field(extraction.get(field)):
                gains[field] += 1
    return gains


if __name__ == "__main__":
    main()
