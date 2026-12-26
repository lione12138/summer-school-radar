"""Diagnostic streaks over observed full-scan dates. Run-based gates are separate."""

from __future__ import annotations

from datetime import date
import re


DAY_METRICS = ("scanned", "failed", "stale_if_error", "no_fallback", "empty")
_STAGES = {
    "access_challenge", "tls_error", "dns_error", "timeout", "fetch_failed", "stale_if_error",
    "records_found", "collector_unattributed", "collector_empty", "no_extraction", "linked_fetch_failed",
    "no_eligible_page", "listing_empty",
}
_ACTIONS = {
    "access": "Check for a public catalogue or an official feed. Respect access restrictions.",
    "tls": "Check the official hostname and certificate chain with verification enabled.",
    "network": "Check DNS and connectivity from the scheduled scanner.",
    "other": "Verify the registered URL and supported request method against the current official listing.",
    "stale": "Check the last live response and cache age before the fallback expires.",
}


def _day(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _outcomes(row: dict) -> dict[str, bool]:
    failed = row.get("status") == "failed"
    stale = row.get("stale_if_error") is True or row.get("coverage_stage") == "stale_if_error"
    return {
        "scanned": True,
        "failed": failed,
        "stale_if_error": failed and stale,
        "no_fallback": failed and not stale,
        "empty": row.get("status") == "healthy" and (
            row.get("extracted_records") == 0
            or ("extracted_records" not in row and row.get("extraction_health") == "no_records")
        ),
    }


def _observed(row: dict) -> dict[str, int]:
    counts = row.get("observed_days")
    if isinstance(counts, dict) and all(type(counts.get(k)) is int and counts[k] >= 0 for k in DAY_METRICS):
        return counts
    # A dated legacy snapshot establishes one observation, even after many attempts.
    return {key: int(value) for key, value in _outcomes(row).items()}


def observe_scan_day(row: dict, previous: dict, generated: object) -> None:
    """Keep the final result per date, including when a retry changes the outcome."""
    today = _day(row.get("last_attempt"))
    if today is None:
        return
    prior = _day(previous.get("last_attempt") or generated)
    base = {}
    if prior == today:
        base = previous.get("before_scan_day", {})
    elif prior and prior < today and previous.get("status") in ("healthy", "failed"):
        base = _observed(previous)
    # Store only a fixed set of counters, never the previous source row.
    outcomes = _outcomes(row)
    counts = {
        key: base[key] for key in outcomes
        if isinstance(base, dict) and type(base.get(key)) is int and base[key] > 0
    }
    if counts:
        row["before_scan_day"] = counts
    row["observed_days"] = {
        key: counts.get(key, 0) + 1 if observed else 0 for key, observed in outcomes.items()
    }


def day_streak_totals(health: list[dict], generated: object = None) -> dict[str, dict[str, int]]:
    """Count sources meeting each minimum. Omit windows with no observable history."""
    rows = [
        _observed(row) for row in health
        if isinstance(row, dict) and not row.get("deferred_until") and row.get("status") in ("healthy", "failed")
        and _day(row.get("last_attempt") or generated)
    ]
    return {
        str(days): {key: sum(row[key] >= days for row in rows) for key in DAY_METRICS}
        for days in (1, 2, 3, 5, 8)
        if any(row["scanned"] >= days for row in rows)
    }


def _known_stage(stage: object) -> bool:
    return isinstance(stage, str) and (stage in _STAGES or bool(re.fullmatch(r"http_[45][0-9]{2}", stage)))


def stage_totals(stages: dict) -> dict[str, int]:
    """Only scanner reason codes and numerical counts belong in an audit."""
    return {key: n for key, n in stages.items() if _known_stage(key) and type(n) is int and n >= 0}


def _failure_group(stage: str) -> str:
    if stage == "stale_if_error":
        return "stale"
    if stage in {"access_challenge", "http_401", "http_403", "http_429", "http_451"}:
        return "access"
    if stage == "tls_error":
        return "tls"
    if stage in {"dns_error", "timeout", "http_408", "http_504"}:
        return "network"
    return "other"


def persistent_failures(health: list[dict], generated: object, *, minimum_runs: int) -> dict:
    """Group the latest failure reason. The observed streak can span different causes."""
    groups = {key: [] for key in _ACTIONS}
    for row in health:
        if not isinstance(row, dict) or row.get("status") != "failed":
            continue
        runs = row.get("consecutive_failures")
        if type(runs) is not int or runs < minimum_runs:
            continue
        name = row.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[\w ,.'’–+()-]{1,128}", name):
            name = "Unidentified source"
        stage = "stale_if_error" if row.get("stale_if_error") is True else row.get("coverage_stage")
        if not _known_stage(stage):
            stage = "fetch_failed"
        last = _day(row.get("last_success"))
        days = _observed(row)["failed"] if _day(row.get("last_attempt") or generated) else None
        groups[_failure_group(stage)].append({
            "name": name, "stage": stage, "failed_days": days, "consecutive_failures": runs,
            "last_success": last.isoformat() if last else None,
        })
    for rows in groups.values():
        rows.sort(key=lambda r: (-(r["failed_days"] or 0), -r["consecutive_failures"], r["name"]))
    return {"minimum_runs": minimum_runs, "groups": {
        key: {"action": _ACTIONS[key], "sources": rows} for key, rows in groups.items() if rows
    }}
