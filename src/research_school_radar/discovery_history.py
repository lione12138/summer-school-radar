"""Short-lived ranking hints from the last completed private discovery report."""
from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from typing import NamedTuple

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


def _capture(reports: Path, manifest: dict) -> dict:
    day = date.fromisoformat(manifest["generated"]).isoformat()
    stats = manifest["ai"]["broad_discovery"]
    capture = json.loads((reports / f"{day}.discovery.json").read_text(encoding="utf-8-sig"))
    if (capture["generated"] != day or capture["query_round"] != stats["query_round"]
            or len(capture["results"]) != stats["results"] or not isinstance(capture["outcomes"], list)
            or set(capture["accepted_urls"]) - {row["url"] for row in capture["outcomes"]}):
        raise ValueError("Incomplete discovery capture")
    return capture


class SearchRotation(NamedTuple):
    round_number: int
    misses: dict


def private_rotation(work: Path, production_path: Path, *, today: date) -> SearchRotation | None:
    """Continue a validated private search without advancing the production scan."""
    try:
        production = json.loads(production_path.read_text(encoding="utf-8-sig"))
        marker = json.loads((work / "latest.json").read_text(encoding="utf-8-sig"))
        day = date.fromisoformat(marker["generated"])
        if (production["mode"] != "full" or production["healthy"] is not True
                or not date.fromisoformat(production["generated"]) < day < today
                or marker["mode"] != "quota_audit" or marker["published"] is not False
                or marker["serper_enabled"] is not True):
            return None
        reports = work / "reports"
        manifest = json.loads((reports / f"{day}.manifest.json").read_text(encoding="utf-8-sig"))
        stats = marker["discovery"]
        number = stats["query_round"]
        if (manifest["mode"] != "quota_audit" or manifest["published"] is not False
                or manifest["generated"] != marker["generated"] or manifest["healthy"] is not True
                or manifest["ai"]["broad_discovery_enabled"] is not True
                or manifest["ai"]["broad_discovery"] != stats or type(number) is not int
                or number <= production["ai"]["broad_discovery"]["query_round"]):
            return None
        capture = _capture(reports, manifest)
        if (capture["search_errors"] or not capture["queries"] or len(capture["queries"]) != stats["queries"]
                or len(capture["accepted_urls"]) != stats["prefilter_passed"]
                or len(capture["selected_urls"]) != stats["results_accepted"]):
            return None
        return SearchRotation(number + 1, recent_misses(capture, today=today, round_number=number + 1))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def load_misses(reports: Path, manifest: dict, *, today: date, round_number: int) -> dict:
    """Missing, partial or mismatched captures leave ordinary ranking intact."""
    try:
        if manifest["mode"] != "full" or manifest["healthy"] is not True:
            return {}
        return recent_misses(_capture(reports, manifest), today=today, round_number=round_number)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}


def backfill_urls(hits, history: dict) -> set[str]:
    """A new edition or changed title on the same document gets normal priority."""
    return {hit.url for hit in hits if hit.title.strip()
            and history.get(_document(hit.url), {}).get("title") == _title(hit.title)}
