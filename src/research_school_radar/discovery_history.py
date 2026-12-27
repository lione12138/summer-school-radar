"""Short-lived ranking hints from the last completed private discovery report."""
from __future__ import annotations

from datetime import date
import json
from pathlib import Path

from .discovery_filter import discovery_url_key
from .utils import clean_space, content_hash


def _title(value: str) -> str:
    return content_hash(clean_space(value).casefold())


def _document(url: str) -> str:
    return content_hash(discovery_url_key(url))


def recent_misses(capture: dict, *, today: date, round_number: int) -> dict:
    """Only previously fetched pages can move behind fresh calls.

    History travels with the private capture. A budget skip does not extend
    the window. Any real attempt replaces the previous observation.
    """
    scanned = date.fromisoformat(capture["generated"])
    if not 0 <= (today - scanned).days <= 7 or capture["query_round"] != round_number - 1:
        return {}
    results = {row["url"]: row["title"] for row in capture["results"] if row.get("retained")}
    history = dict(capture.get("recent_misses", {}))
    outcomes = [*capture["outcomes"], *capture.get("rechecks", [])]
    # A listing can have no extractable record of its own and still lead
    # to a verified call. The child refers to the parent's final URL.
    linked = {_document(row["linked_from"]) for row in outcomes if row.get("linked_from")}
    for row in outcomes:
        if row["outcome"] == "page_budget":
            continue
        url = row["url"]
        key = _document(url)
        history.pop(key, None)
        if not row.get("fetched") or not results.get(url) or row.get("tracks") or row.get("linked_from"):
            continue
        if _document(row.get("resolved_url") or url) in linked:
            continue
        if row["outcome"] not in {"hard_conditions", "no_extraction", "audit_rejected"}:
            continue
        if row["outcome"] == "audit_rejected" and not row.get("audit_fields"):
            continue
        history[key] = {
            "day": scanned.isoformat(), "round": capture["query_round"],
            "title": _title(results[url]), "deadline": row.get("deadline"),
        }
    kept = {}
    for key, entry in history.items():
        if not (1 <= round_number - entry["round"] <= 4 and 0 <= (today - date.fromisoformat(entry["day"])).days <= 7):
            continue
        if entry["deadline"] and 0 <= (date.fromisoformat(entry["deadline"]) - today).days <= 7:
            continue
        kept[key] = entry
    return kept


def load_misses(reports: Path, manifest: dict, *, today: date, round_number: int) -> dict:
    """Missing, partial or mismatched captures leave ordinary ranking intact."""
    try:
        if manifest["mode"] != "full" or manifest["healthy"] is not True:
            return {}
        day = date.fromisoformat(manifest["generated"]).isoformat()
        stats = manifest["ai"]["broad_discovery"]
        capture = json.loads((reports / f"{day}.discovery.json").read_text(encoding="utf-8-sig"))
        if (capture["generated"] != day or capture["query_round"] != stats["query_round"]
                or len(capture["results"]) != stats["results"] or not isinstance(capture["outcomes"], list)
                or set(capture["accepted_urls"]) - {row["url"] for row in capture["outcomes"]}):
            return {}
        return recent_misses(capture, today=today, round_number=round_number)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}


def backfill_urls(hits, history: dict) -> set[str]:
    """A new edition or changed title on the same document gets normal priority."""
    return {hit.url for hit in hits if hit.title.strip()
            and history.get(_document(hit.url), {}).get("title") == _title(hit.title)}
