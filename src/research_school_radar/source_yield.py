"""Source-level follow-up signals. Never used for approving a candidate."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
import re

from .date_extraction import _all_deadlines, _date_ranges
from .future_call import application_hint, future_call_signal
from .models import Candidate, Page
from .run_date import current_date

_TRAINING = re.compile(
    r"\b(?:summer|winter|autumn|spring|fall|field|doctoral|research|training|advanced) "
    r"(?:school|institute|course|programme?|research|fellowship)|\bREU\b"
    r"|\bresearch experiences? for undergraduates?\b", re.I,
)
_APPLY = re.compile(r"\b(?:apply|application|applications|registration|register|deadline|how to apply)\b", re.I)
_PRIORITY = ("future_dates_and_call", "future_dates", "application_signal", "past_dates_only", "no_dated_signal")


def page_signal(page: Page, today: date) -> str:
    """Signals must be on one page. Neither a month nor an isolated year counts as a date."""
    text = page.text
    if not _TRAINING.search(f"{page.title} {text}"):
        return "no_dated_signal"
    dates = _date_ranges(text)
    deadlines = _all_deadlines(text)
    future = any(start >= today for start, _, _ in dates)
    if future and any(d >= today for d, _ in deadlines):
        return "future_dates_and_call"
    if future:
        return "future_dates"
    if any(d >= today for d, _ in deadlines):
        return "application_signal"
    if dates or deadlines:
        return "past_dates_only" if all(end < today for _, end, _ in dates) else "no_dated_signal"
    if _APPLY.search(text):
        return "application_signal"
    return "no_dated_signal"


def record_signal(rows: list[Candidate]) -> str:
    """Summarize scanner records separately from final publication counts."""
    active = [item for item in rows if item.deadline_status == "open"]
    if active:
        if any(not item.failed_hard_conditions for item in active):
            return "open_scanner_record"
        if any(item.failed_hard_conditions == ["in-person status is uncertain"] for item in active):
            return "missing_attendance"
        if any(item.failed_hard_conditions == ["duration is uncertain"] for item in active):
            return "missing_duration"
        return "open_with_blockers"
    if any(item.deadline_status == "not_open" for item in rows):
        return "not_open_yet"
    if rows and all(item.deadline_status == "closed" for item in rows):
        return "closed_only"
    return "deadline_unconfirmed" if rows else "not_retained"


def explain_empty_sources(health: list[dict], skips: dict[str, list[str]]) -> dict[str, int]:
    """Count each observed gate once per empty source, even for repeated child pages."""
    counts = Counter()
    for row in health:
        if row.get("coverage_stage") != "no_extraction" or row.get("status") != "healthy":
            continue
        reasons = sorted(set(skips.get(row["name"], []))) or ["unattributed"]
        row["extraction_blockers"] = reasons
        counts.update(reasons)
    return dict(sorted(counts.items()))


def summarize_yield(health: list[dict], pages: list[Page], records: dict[str, str]) -> dict[str, int]:
    """Assign one outcome per attempted source. Skip deferred rows and untrusted stale pages."""
    grouped = defaultdict(list)
    for page in pages:
        if not page.stale_if_error:
            grouped[page.source.name].append(page)
    today = current_date()
    counts = Counter()
    for row in health:
        row.pop("future_call_signal", None)
        row.pop("application_hint", None)
        name = row["name"]
        stage = row["coverage_stage"]
        if row["status"] != "healthy" or row.get("stale_if_error"):
            signal = "unavailable"
        elif row.get("public_open_records"):
            signal = "published_open"
        elif stage == "records_found":
            signal = records.get(name, "not_retained")
        elif stage == "no_extraction":
            observed = defaultdict(list)
            for page in grouped[name]:
                observed[page_signal(page, today)].append(page)
            signal = next((s for s in _PRIORITY if s in observed), "no_dated_signal")
            if signal == "future_dates":
                dated = observed[signal]
                row["future_call_signal"] = future_call_signal(dated[0], today) if len(dated) == 1 else "check_dates"
            elif signal == "application_signal":
                calls = observed[signal]
                row["application_hint"] = application_hint(calls[0], today) if len(calls) == 1 else "check_call"
        else:
            signal = stage
        row["yield_signal"] = signal
        counts[signal] += 1
    return dict(sorted(counts.items()))
