"""Offline edition-level recall on an independently checked official URL sample."""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
from urllib.parse import urlsplit

from .rank import canonical_url

DEFAULT_GOLD = Path("benchmarks/discovery-2026-12.json")


def _index(gold: dict) -> tuple[dict, dict]:
    reference = date.fromisoformat(gold["as_of"])
    programmes, aliases = {}, {}
    for school in gold["programmes"]:
        key = school["id"]
        deadline, start, end = (date.fromisoformat(school[field]) for field in ("deadline", "start", "end"))
        if key in programmes or not reference <= deadline <= start <= end:
            raise ValueError(f"Duplicate or out-of-window gold edition: {key}")
        programmes[key] = school
        for link in (school["url"], *school.get("aliases", [])):
            url = canonical_url(link)
            parts = urlsplit(url)
            if not parts.hostname or not parts.path.strip("/") or parts.scheme not in {"http", "https"}:
                raise ValueError(f"Expected a specific public programme URL for {key}")
            if aliases.setdefault(url, key) != key:
                raise ValueError("Ambiguous URL shared by two benchmark editions")
    if not programmes:
        raise ValueError("No reference editions")
    return programmes, aliases


def evaluate(gold: dict, capture: dict) -> dict:
    """Count one hit per named edition per stage, never infer later stages.

    A partner link can reach a page never returned directly by search. A
    known source can match search without being fetched again by discovery.
    A stale edition on a reused URL must not earn a publication hit.
    """
    programmes, aliases = _index(gold)
    stages = ("search", "accepted", "fetched", "extracted", "audited", "published")
    matched = {stage: set() for stage in stages}
    observed = set()
    mismatch = set()
    if capture.get("results"):
        observed.add("search")
        for hit in capture["results"]:
            if key := aliases.get(canonical_url(hit.get("url", ""))):
                matched["search"].add(key)
        if "accepted_urls" in capture:
            observed.add("accepted")
            for url in capture["accepted_urls"]:
                if key := aliases.get(canonical_url(url)):
                    matched["accepted"].add(key)
        if "outcomes" in capture:
            observed.update(stages[2:])
    for row in capture.get("outcomes", []):
        final = row.get("resolved_url", row["url"])
        key = aliases.get(canonical_url(final))
        if not key:
            continue
        for stage in ("fetched", "extracted", "audited"):
            if row.get(stage):
                matched[stage].add(key)
        if row["outcome"] == "published":
            school = programmes[key]
            if (row.get("start_date"), row.get("end_date"), row.get("deadline")) == (
                school["start"], school["end"], school["deadline"]
            ):
                matched["published"].add(key)
            else:
                mismatch.add(key)

    size = len(programmes)
    return {
        "as_of": gold["as_of"], "scan_date": capture.get("generated"), "sample_size": size,
        "hits": {s: len(matched[s]) if s in observed else None for s in stages},
        "recall": {s: round(len(matched[s]) / size, 4) if s in observed else None for s in stages},
        "matches": {s: sorted(matched[s]) for s in stages if s in observed},
        "misses": {s: sorted(set(programmes) - matched[s]) for s in stages if s in observed},
        "edition_mismatch": sorted(mismatch),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, required=True, help="A private YYYY-MM-DD.discovery.json report")
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    args = parser.parse_args()
    gold = json.loads(args.gold.read_text(encoding="utf-8"))
    capture = json.loads(args.capture.read_text(encoding="utf-8"))
    print(json.dumps(evaluate(gold, capture), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
