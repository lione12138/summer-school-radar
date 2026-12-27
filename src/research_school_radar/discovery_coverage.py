"""Compare a private discovery capture with open public editions, entirely offline."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date
import json
from pathlib import Path

from .discovery_benchmark import REFERENCE_SETS, _document, _lookup, _measure, active_references


def _directory(payload, active, aliases):
    """A shared page, a tracking parameter or another year's call is not an edition."""
    records = payload.get("opportunities")
    if not isinstance(records, list):
        raise ValueError("Expected the public opportunities API")
    matches = defaultdict(set)
    for row in records:
        if row["application_status"] != "open":
            continue
        keys = {_lookup(aliases, _document(row.get(field) or "")) for field in ("source_url", "official_url")}
        keys.discard(None)
        if len(keys) != 1:
            continue
        key = keys.pop()
        ref = active.get(key)
        if ref and (row["start_date"], row["end_date"], row["application_deadline"]) == (
                ref["start"], ref["end"], ref["deadline"]):
            matches[key].add(row["edition_id"])
    return {k for k, v in matches.items() if len(v) == 1}, {k for k, v in matches.items() if len(v) > 1}


def compare(capture, manifest, directory, *, previous=None, references=REFERENCE_SETS):
    """Measure inventory independently of the path used to rediscover each call."""
    day = date.fromisoformat(manifest["generated"])
    discovery = manifest["ai"]["broad_discovery"]
    if (capture.get("generated") != day.isoformat() or directory.get("generated") != day.isoformat()
            or capture.get("query_round") is None or capture["query_round"] != discovery["query_round"]
            or not all(isinstance(capture.get(k), list) for k in ("results", "accepted_urls", "outcomes"))
            or not capture["results"] or len(capture["results"]) != discovery["results"]):
        raise ValueError("Expected a matching scan, capture and same-day public directory")
    _, active, aliases = active_references(references, day)
    if not active:
        raise ValueError("No active reference editions")
    score = _measure(active, aliases, capture, as_of=day.isoformat(), live=True)
    found = set(score["matches"]["search"])
    current, ambiguous = _directory(directory, active, aliases)
    before, uncertain = set(), set()
    if previous is not None:
        if date.fromisoformat(previous["generated"]) > day:
            raise ValueError("Previous directory is newer than the scan")
        before, uncertain = _directory(previous, active, aliases)
    details = defaultdict(set)
    for row in capture["outcomes"]:
        key = _lookup(aliases, _document(row["url"]))
        if key in found:
            outcome = row.get("outcome", "unknown")
            if outcome == "fetch_failed" and row.get("failure_reason"):
                outcome += "/" + row["failure_reason"]
            details[key].add(outcome)
    return {
        "scan_date": day.isoformat(), "query_round": capture["query_round"], "sample_size": len(active),
        "directory_matches": sorted(current), "ambiguous": sorted(ambiguous),
        "directory_recall": round(len(current) / len(active), 4),
        "search_hits": len(found), "search_in_directory": len(found & current),
        "search_gaps": sorted(found - current - ambiguous),
        "already_listed": sorted(found & current & before) if previous is not None else None,
        "newly_listed": sorted((found & current) - before - uncertain) if previous is not None else None,
        "previous_ambiguous": sorted(uncertain) if previous is not None else None,
        "search_outcomes": {k: sorted(details[k]) for k in sorted(found)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("capture", "manifest", "directory", "previous"):
        parser.add_argument("--" + flag, type=Path, required=flag != "previous")
    args = parser.parse_args()
    data = {k: json.loads(p.read_text(encoding="utf-8-sig")) for k, p in vars(args).items() if p}
    print(json.dumps(compare(**data), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
