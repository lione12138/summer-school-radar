"""Reconcile source observations without changing candidate or collector IDs."""

from collections import Counter
import json
from pathlib import Path
import re
from typing import Iterable

from .models import Source


def validate_health_ids(registry: list[dict]) -> None:
    """Legacy configs may omit IDs. Never silently combine two tracked sources."""
    seen: set[str] = set()
    names: set[str] = set()
    for row in registry:
        # Within a scan, coverage counters are still grouped by display name.
        name = row.get("name")
        if name and name in names:
            raise ValueError(f"Duplicate source name: {name}")
        if name:
            names.add(name)
        if "health_id" not in row:
            continue
        key = row["health_id"]
        if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key):
            raise ValueError(f"Invalid health_id for {row.get('name')}: {key!r}")
        if key in seen:
            raise ValueError(f"Duplicate health_id: {key}")
        seen.add(key)


def read_source_snapshot(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def _unique(rows: list[dict], field: str) -> dict[str, dict]:
    counts = Counter(row.get(field) for row in rows if isinstance(row.get(field), str))
    return {row[field]: row for row in rows if isinstance(row.get(field), str)
            and row[field] and counts[row[field]] == 1}


def with_snapshot_urls(full: dict | None, snapshot: list[dict]) -> dict | None:
    """Pre-migration manifests identified sources only by name. Join their sibling snapshot once."""
    if not full or not snapshot:
        return full
    by_name = _unique(snapshot, "name")
    health = []
    for row in full.get("source_health", []):
        if not isinstance(row, dict):
            continue
        old = by_name.get(row.get("name"), {})
        if not row.get("health_id") and not old.get("health_id") and old.get("url"):
            row = {"source_url": old["url"], **row}
        health.append(row)
    return {**full, "source_health": health}


def _identity(source: Source | dict) -> dict:
    if isinstance(source, Source):
        return {"name": source.name, "health_id": source.health_id, "url": source.url}
    return {**source, "url": source.get("url") or source.get("source_url") or source.get("retry_url")}


def match_sources(sources: Iterable[Source | dict], previous: Iterable[dict]) -> dict[str, dict]:
    """Join by ID, falling back to unambiguous legacy name or exact URL only."""
    prior = [_identity(row) for row in previous if isinstance(row, dict)]
    by_id = _unique(prior, "health_id")
    by_name = _unique(prior, "name")
    by_url = _unique(prior, "url")
    matches = {}
    for source in sources:
        current = _identity(source)
        match = by_id.get(current.get("health_id"))
        if not match:
            named = by_name.get(current.get("name"))
            linked = by_url.get(current.get("url"))
            if named and linked and named is not linked:
                continue
            match = named or linked
            if not match or match.get("health_id"):
                continue
        matches[current["name"]] = match
    # A reused name and a renamed source still pointing at the legacy URL can
    # otherwise inherit the same streak. Leave both unobserved if ambiguous.
    counts = Counter(map(id, matches.values()))
    return {name: row for name, row in matches.items() if counts[id(row)] == 1}


def source_history(sources: Iterable[Source | dict], full: dict | None) -> dict[str, dict]:
    """Expose old observations under today's names. Keep the observed URL for retry checks."""
    if not full:
        return {}
    registry = [_identity(source) for source in sources]
    history = match_sources(registry, full.get("source_health", []))
    for source in registry:
        name = source["name"]
        if name not in history:
            continue
        record = history[name]
        observed_url = record.pop("url", None)
        if source.get("health_id"):
            record["health_id"] = source["health_id"]
            if observed_url:
                record.setdefault("source_url", observed_url)
        if record.get("name") and record["name"] != name:
            names = [*record.get("previous_names", []), record["name"]]
            record["previous_names"] = list(dict.fromkeys(n for n in names if n != name))
        record["name"] = name
    return history
