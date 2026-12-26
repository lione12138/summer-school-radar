"""Diagnostic streaks over observed full-scan dates. Run-based gates are separate."""

from __future__ import annotations

from datetime import date


DAY_METRICS = ("scanned", "failed", "stale_if_error", "no_fallback", "empty")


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
        if isinstance(row, dict) and row.get("status") in ("healthy", "failed")
        and _day(row.get("last_attempt") or generated)
    ]
    return {
        str(days): {key: sum(row[key] >= days for row in rows) for key in DAY_METRICS}
        for days in (1, 2, 3, 5, 8)
        if any(row["scanned"] >= days for row in rows)
    }
