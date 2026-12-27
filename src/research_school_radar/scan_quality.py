"""Product-quality metrics, separate from transport availability gates."""

from __future__ import annotations

from collections import Counter, defaultdict
import re
from typing import Any, Iterable
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .evidence import document_key
from .models import Candidate, Page, Source
from .publication import is_archive_candidate, is_display_candidate
from .review import build_review_queue
from .source_day_streaks import observe_scan_day
from .source_history import source_history
from .source_yield import record_signal


PERSISTENT_FAILURE_THRESHOLD = 5


def _failure_stage(message: str) -> str:
    """Expose a bounded reason code only. Exceptions can contain private URLs."""
    lower = re.sub(r"https?://\S+", "", message.lower())
    if any(term in lower for term in ("cloudflare", "challenge", "captcha", "human verification")):
        return "access_challenge"
    if any(term in lower for term in ("ssl", "certificate", "tls")):
        return "tls_error"
    if any(term in lower for term in ("getaddrinfo", "name resolution", "nameresolutionerror")):
        return "dns_error"
    if "timeout" in lower or "timed out" in lower:
        return "timeout"
    status = re.search(
        r"\b(?:http\s*|status(?: code)?[:= ]+|(?=[45]\d\d (?:client|server) error))([45]\d\d)\b", lower
    )
    return f"http_{status[1]}" if status else "fetch_failed"


def mark_empty_listings(health: list[dict], listings: Iterable[Page]) -> dict[str, int]:
    """An empty-state message describes this listing, never the whole institution."""
    empty = set()
    for page in listings:
        if re.search(r"\bno (?:training )?(?:courses|schools|events) are currently listed\b", page.text, re.I):
            empty.add(page.source.name)
        elif "no results found" in page.text.lower() and re.search(
            r"\b(?:course|training|events?) (?:directory|listing|calendar)\b", page.text, re.I
        ):
            main = BeautifulSoup(page.html, "html.parser").select_one('main, [role="main"]') if page.html else None
            content = main.get_text(" ", strip=True) if main else page.text
            if re.search(r"\bno results found[.!]?\s*$", content, re.I):
                empty.add(page.source.name)
    for row in health:
        if row.get("coverage_stage") == "no_eligible_page" and row["name"] in empty:
            row["coverage_stage"] = "listing_empty"
    return dict(sorted(Counter(row["coverage_stage"] for row in health).items()))


def explain_coverage(health, sources, candidate_pages, collection_errors, linked_errors, collector_outcomes, *, listings=()):
    """Locate the last observed stage, without guessing whether a school exists."""
    inputs = Counter(page.source.name for page in candidate_pages)
    failures = defaultdict(Counter)
    for error in linked_errors:
        owner, _, detail = error.partition(" linked page ")
        failures[owner][_failure_stage(detail)] += 1
    collectors = {item.name: item for item in collector_outcomes}
    by_name = {source.name: source for source in sources}
    for item in health:
        name = item["name"]
        source = by_name[name]
        outcome = collectors.get(source.collector)
        if item.get("stale_if_error"):
            stage = "stale_if_error"
        elif item["status"] == "failed":
            message = " ".join(outcome.errors) if outcome else next(
                (error for error in collection_errors if error.startswith(name + ": ")), ""
            )
            stage = _failure_stage(message)
        elif item.get("extracted_records", 0):
            stage = "records_found"
        elif source.collector:
            stage = "collector_unattributed" if outcome and outcome.candidate_count else "collector_empty"
        elif inputs[name]:
            stage = "no_extraction"
        elif failures[name]:
            stage = "linked_fetch_failed"
        else:
            stage = "no_eligible_page"
        if source.monthly_on_403 and stage == "http_403":
            item["retry_url"] = source.url
        # A successful listing can still lose a subset of its detail pages.
        # Keep only reason counts, never the URL or the exception text.
        reasons = failures[name]
        item.update(coverage_stage=stage, extraction_pages=inputs[name], linked_fetch_failures=sum(reasons.values()))
        if reasons:
            item["linked_failure_reasons"] = dict(sorted(reasons.items()))
        else:
            item.pop("linked_failure_reasons", None)
    return mark_empty_listings(health, listings)


def persistent_source_failures(health: list[dict[str, Any]]) -> list[str]:
    return sorted(str(item["name"]) for item in health
                  if item.get("name") and int(item.get("consecutive_failures") or 0) >= PERSISTENT_FAILURE_THRESHOLD)


def build_scan_quality(
    scanner: list[Candidate], display: list[Candidate], sources: list[Source], pages: list[Page],
    *, extracted: list[Candidate] | None = None, retained: list[Candidate] | None = None,
) -> dict[str, Any]:
    by_url = {source.url.rstrip("/"): source.name for source in sources}
    by_id = {source.source_id: source.name for source in sources}
    by_url.update({page.url.rstrip("/"): page.source.name for page in pages if page.source.layer != "discovery"})
    by_host: dict[str, set[str]] = defaultdict(set)
    registered: dict[str, list[Source]] = defaultdict(list)
    for source in sources:
        by_host[urlsplit(source.url).hostname or ""].add(source.name)
        registered[document_key(source.url)].append(source)

    def source_name(candidate: Candidate) -> str:
        if candidate.source_layer == "discovery":
            # A registered programme can deliberately retain discovery trust.
            # Attribute its statistics without changing the audit or using a
            # same-host match for unrelated search results.
            owners = registered.get(document_key(candidate.source_url), [])
            if len(owners) == 1 and owners[0].layer == "discovery":
                owner = owners[0]
                if owner.programme_key and owner.programme_key == candidate.programme_key:
                    return owner.name
            return "discovery"
        if candidate.registry_id in by_id:
            return by_id[candidate.registry_id]
        exact = by_url.get(candidate.source_url.rstrip("/"))
        if exact:
            return exact
        names = by_host.get(urlsplit(candidate.source_url).hostname or "", set())
        return next(iter(names)) if len(names) == 1 else "unattributed"

    records = defaultdict(list)
    for candidate in scanner:
        records[source_name(candidate)].append(candidate)
    scanner_counts = Counter({name: len(items) for name, items in records.items()})
    extracted_counts = Counter(source_name(candidate) for candidate in (extracted if extracted is not None else scanner))
    signals = {name: record_signal(items) for name, items in records.items()}
    if retained is not None:
        # An explicit exclusion acts after extraction. Deduplication and
        # ranking can also drop records, so compare at the override boundary.
        kept = {source_name(candidate) for candidate in retained}
        for name in extracted_counts.keys() - kept:
            signals.setdefault(name, "excluded_by_override")
    public_counts = Counter(source_name(candidate) for candidate in display if is_display_candidate(candidate))
    return {
        "scanner_records": len(scanner),
        "scanner_signals": signals,
        "public_open_records": sum(is_display_candidate(candidate) for candidate in display),
        "archive_records": sum(is_archive_candidate(candidate) for candidate in display),
        "review_records": len(build_review_queue(scanner)),
        "missing_fields": {
            "deadline": sum(candidate.deadline is None for candidate in scanner),
            "duration": sum(candidate.duration_days is None for candidate in scanner),
            "mode": sum(candidate.mode == "uncertain" for candidate in scanner),
            "financial_access": sum(candidate.financial_access_status == "unresolved" for candidate in scanner),
        },
        "per_source": {
            name: {"scanner_records": scanner_counts[name], "extracted_records": extracted_counts[name],
                   "public_open_records": public_counts[name],
                   "extraction_health": "records_found" if extracted_counts[name] else "no_records"}
            for name in sorted({source.name for source in sources} | set(scanner_counts) | set(public_counts) | set(extracted_counts))
        },
    }


def attach_extraction_health(health: list[dict], quality: dict, previous: object) -> None:
    """Zero output is an observation, not proof that the source has no events."""
    from .scan_health import _latest_full_scan
    prior = _latest_full_scan(previous) or {}
    by_name = source_history(health, prior)
    for item in health:
        item['fetch_health'] = item['status']
        item.update(quality['per_source'].get(item['name'], {}))
        success = item['fetch_health'] == 'healthy'
        empty = item.get('extracted_records', 0) == 0
        item['extraction_health'] = ('no_records' if empty else 'records_found') if success else 'unavailable'
        item['consecutive_empty_scans'] = (
            int(by_name.get(item['name'], {}).get('consecutive_empty_scans', 0)) + 1
            if success and empty else 0
        )
        observe_scan_day(item, by_name.get(item['name'], {}), prior.get('generated'))
