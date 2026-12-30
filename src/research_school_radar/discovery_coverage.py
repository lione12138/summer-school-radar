"""Compare a private discovery capture with open public editions, entirely offline."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date
import json
from pathlib import Path

from .discovery_benchmark import REFERENCE_SETS, _document, _lookup, _measure, active_references
from .discovery_filter import discovery_url_key


def _directory(payload, active, aliases):
    """A shared page, a tracking parameter or another year's call is not an edition."""
    records = payload.get("opportunities")
    if not isinstance(records, list):
        raise ValueError("Expected the public opportunities API")
    matches = defaultdict(set)
    ambiguous = set()
    for row in records:
        if row["application_status"] != "open":
            continue
        keys = {_lookup(aliases, _document(row.get(field) or ""))
                for field in ("source_url", "official_url", "application_url")}
        keys.discard(None)
        if len(keys) != 1:
            ambiguous.update(keys.intersection(active))
            continue
        key = keys.pop()
        ref = active.get(key)
        if not ref:
            continue
        # The outer window and latest deadline can span distinct optional
        # courses. Match one real session, including its own application date.
        expected = ref["start"], ref["end"], ref["deadline"]
        schedules = row.get("sessions") or [row]
        count = sum(
            (part.get("start_date"), part.get("end_date"), part.get("application_deadline")) == expected
            for part in schedules if isinstance(part, dict)
        )
        if count == 1:
            matches[key].add(row["edition_id"])
        elif count > 1:
            ambiguous.add(key)
    ambiguous.update(key for key, ids in matches.items() if len(ids) > 1)
    return set(matches) - ambiguous, ambiguous


def _open_index(directory):
    """Use the actual directory, including independently reviewed curated entries."""
    by_id, by_call = {}, defaultdict(set)
    for row in directory["opportunities"]:
        if row["application_status"] != "open":
            continue
        uid = row["edition_id"]
        if not uid or uid in by_id:
            raise ValueError("Open editions need unique IDs")
        by_id[uid] = row
        dates = row["start_date"], row["end_date"]
        if all(dates):
            if row.get("programme_id"):
                by_call["programme", row["programme_id"], dates].add(uid)
            if row.get("source_url"):
                by_call["url", discovery_url_key(row["source_url"]), dates].add(uid)
    return by_id, by_call


def _search_inventory(capture, directory, previous):
    """Count approved search paths separately from matches in the reference sample."""
    current, calls = _open_index(directory)
    reached, unresolved = set(), 0
    for page in capture["outcomes"]:
        for outcome in page.get("tracks") or [page]:
            if outcome.get("outcome") != "published":
                continue
            uid = outcome.get("edition_id") or outcome.get("identity_key")
            if not uid:  # Legacy captures predate explicit edition IDs.
                url = discovery_url_key(page.get("resolved_url") or page["url"])
                dates = outcome.get("start_date"), outcome.get("end_date")
                matches = calls["url", url, dates]
                if len(matches) == 1:
                    uid = next(iter(matches))
            if uid in current:
                reached.add(uid)
            else:
                unresolved += 1
    result = {"reached": sorted(reached), "unmatched_outcomes": unresolved,
              "known": None, "added": None, "ambiguous": None}
    if previous is None:
        return result
    prior, earlier_calls = _open_index(previous)
    known = reached.intersection(prior)
    uncertain = set()
    for call, ids in calls.items():
        if not earlier_calls.get(call):
            continue
        if len(ids) == len(earlier_calls[call]) == 1:
            known.update(ids & reached)
        else:
            uncertain.update(ids & reached)
    return dict(result, known=sorted(known), ambiguous=sorted(uncertain - known),
                added=sorted(reached - known - uncertain))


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
        "search_inventory": _search_inventory(capture, directory, previous),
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
