"""Offline, fixed-budget replay of captured discovery queues.

Pass one or more *.discovery.json files to python -m research_school_radar.discovery_replay.
Only ranking is rerun. Totals count edition-days or page-days, never predicted
fetches, audits or publications. Older captures lack some ranking inputs.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path

from .discovery_benchmark import REFERENCE_SETS, _measure, active_references
from .discovery_coverage import _directory
from .discovery_filter import discovery_url_key
from .discovery_history import backfill_urls
from .empty_source_recovery import RECHECK_LIMIT, _temporary_urls, budgeted_pages
from .query_metrics import variant_performance
from .search import SearchResult
from .utils import ROOT, load_yaml


def _rerank(capture: dict, day: date, windows) -> tuple[set, set, dict]:
    for key in ("results", "accepted_urls", "selected_urls", "rechecks", "outcomes"):
        if not isinstance(capture.get(key), list):
            raise ValueError(f"Missing or invalid {key} on {day}")
    results = capture["results"]
    if not results:
        raise ValueError(f"Unobserved search on {day}")
    accepted = capture["accepted_urls"]
    selected = set(capture["selected_urls"])
    fixed = set(capture.get("matched_rechecks", []))
    rows = {row["url"]: row for row in capture["outcomes"]}
    outcomes = {url: row["outcome"] for url, row in rows.items()}
    if (len(set(accepted)) != len(accepted) or len(selected) != len(capture["selected_urls"])
            or len(rows) != len(capture["outcomes"]) or not fixed <= selected <= set(accepted) <= rows.keys()
            or any(not outcomes[url] for url in accepted) or any(outcomes[url] == "page_budget" for url in selected)):
        raise ValueError(f"Inconsistent discovery queue on {day}")

    # Restrict to accepted search URLs. Some budget misses were subsequently
    # visited via a link, replacing the page_budget outcome with a real result.
    skipped = {"known_source_page", "registry_unavailable"}
    eligible = selected | {url for url in accepted if outcomes[url] not in skipped}
    owners = {}
    for row in results:
        if row.get("retained", not row.get("rejection")):
            owners.setdefault(row["url"], row)
    if not eligible <= owners.keys():
        raise ValueError(f"Missing retained result on {day}")
    hits = []
    for url in accepted:
        if url in eligible and url not in fixed:
            row = owners[url]
            hits.append(SearchResult(row["title"], url, "", row["query"], row.get("provider", ""),
                                     row.get("position", 0)))

    # Keep both kinds of recorded revisits fixed. Restore any flex positions
    # before ranking so the production selector can yield weak pages first.
    rechecks = len(capture["rechecks"])
    flex = max(0, len(fixed) + rechecks - RECHECK_LIMIT)
    slots = len(selected) - len(fixed)
    protected = {discovery_url_key(url) for url in _temporary_urls(windows, day)}
    ranked = budgeted_pages(
        hits, today=day, limit=slots + flex, flex_slots=flex,
        protected={hit.url for hit in hits if discovery_url_key(hit.url) in protected},
        backfill=backfill_urls(hits, capture.get("recent_misses", {})),
    )
    replayed = fixed | {hit.url for hit in ranked[:slots]}
    if len(replayed) != len(selected):
        raise ValueError(f"Replay did not fill the recorded queue on {day}")

    # This guard also covers published pages outside the reference samples.
    published = {url for url in selected if outcomes[url] == "published"}
    parents = {row["linked_from"] for row in rows.values() if row.get("linked_from") and row["outcome"] == "published"}
    leads = {url for url in selected if rows[url].get("resolved_url", url) in parents}
    missing = [key for key in ("matched_rechecks", "recent_misses") if key not in capture]
    if any("retained" not in row for row in results):
        missing.append("retained")
    return eligible, replayed, {
        "missing_inputs": missing,
        "pages": {
            "search_slots": len(selected), "separate_rechecks": rechecks,
            "replaced": len(selected - replayed), "direct_published": len(published),
            "direct_published_retained": len(published & replayed),
            "published_leads": len(leads), "published_leads_retained": len(leads & replayed),
        },
        "replaced_outcomes": dict(Counter(outcomes[url] for url in sorted(selected - replayed))),
    }


def _round(capture: dict, day: date, references: dict, windows) -> dict:
    eligible, replayed, report = _rerank(capture, day, windows)
    samples, active, aliases = active_references(references, day)

    def measure(pool, queue):
        if not active:
            return {stage: set() for stage in ("search", "accepted", "selected")}
        # Reuse edition-aware URL and title matching without applying any
        # downstream observations to the hypothetical queue.
        data = {"results": capture["results"], "accepted_urls": list(pool), "selected_urls": list(queue)}
        scores = _measure(active, aliases, data, as_of=day.isoformat(), live=True)
        return {stage: set(keys) for stage, keys in scores["matches"].items()}

    actual = measure(capture["accepted_urls"], capture["selected_urls"])
    reranked = measure(eligible, replayed)
    outside = actual["accepted"] - reranked["accepted"]
    known = {row["url"] for row in capture["outcomes"] if row["outcome"] == "known_source_page"}
    known.intersection_update(capture["accepted_urls"])
    already_known = outside & measure(known, [])["accepted"] if outside else set()
    before, after = actual["selected"], reranked["selected"]
    stages = {
        "open": set(active), "search": actual["search"], "accepted": actual["accepted"],
        "eligible": reranked["accepted"], "captured": before, "replayed": after,
    }
    return {
        "date": day.isoformat(), "query_round": capture.get("query_round"), **report,
        "editions": {name: len(keys) for name, keys in stages.items()},
        "samples": {sample: {name: len(keys & ids) for name, keys in stages.items()}
                    for sample, (ids, _) in samples.items()},
        "gained": sorted(after - before), "lost": sorted(before - after),
        "active_ids": sorted(active), "search_ids": sorted(stages["search"]),
        "captured_ids": sorted(before), "replayed_ids": sorted(after),
        "misses": {
            "no_search_match": len(stages["open"] - stages["search"]),
            "filtered": sorted(stages["search"] - stages["accepted"]),
            "known_source_page": sorted(already_known),
            "outside_queue": sorted(outside - already_known),
            "page_budget": sorted(stages["eligible"] - after),
        },
    }


def _inventory(directory: dict, references: dict, day: date, seen: set[str]) -> dict:
    """Compare historical hits to the last day's directory, never to a future edition."""
    if directory.get("generated") != day.isoformat():
        raise ValueError("Expected the public directory from the final capture date")
    samples, active, aliases = active_references(references, day)
    listed, ambiguous = _directory(directory, active, aliases)
    gaps = set(active) - listed - ambiguous
    return {
        "as_of": day.isoformat(), "active": len(active), "listed": len(listed),
        "ambiguous": sorted(ambiguous),
        "listed_without_search_hit": sorted(listed - seen),
        "unlisted_with_search_hit": sorted(gaps & seen),
        "unlisted_without_search_hit": sorted(gaps - seen),
        "samples": {name: {"active": len(ids), "listed": len(ids & listed),
                           "unlisted_without_search_hit": len((ids & gaps) - seen)}
                    for name, (ids, _) in samples.items()},
    }


def replay(captures: list[dict], *, references=REFERENCE_SETS, windows=(), directory=None) -> dict:
    """Compare selection on the same inputs, excluding future and expired labels."""
    dated = {date.fromisoformat(c["generated"]): c for c in captures}
    if not dated or len(dated) != len(captures):
        raise ValueError("Supply one capture per distinct date")
    rounds = [_round(dated[day], day, references, windows) for day in sorted(dated)]
    totals = {}
    for field in ("editions", "pages", "replaced_outcomes"):
        counts = Counter()
        for row in rounds:
            counts.update(row[field])
        totals[field] = dict(counts)
    seen = {}
    for field in ("active", "search", "captured", "replayed"):
        seen[field] = {key for row in rounds for key in row[f"{field}_ids"]}
        totals[f"unique_{field}"] = len(seen[field])
    totals["never_matched"] = sorted(seen["active"] - seen["search"])
    misses = Counter()
    for row in rounds:
        misses.update({key: len(value) if isinstance(value, list) else value for key, value in row["misses"].items()})
    totals["misses"] = dict(misses)
    totals["rounds_with_missing_inputs"] = sum(bool(row["missing_inputs"]) for row in rounds)
    pages = totals["pages"]
    totals["regression"] = (any(row["lost"] for row in rounds)
                            or pages["direct_published"] > pages["direct_published_retained"]
                            or pages["published_leads"] > pages["published_leads_retained"])
    report = {"totals": totals, "rounds": rounds}
    if directory is not None:
        report["directory"] = _inventory(directory, references, max(dated), seen["search"])
    if trials := variant_performance(captures):
        report["query_variants"] = trials
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path, nargs="+")
    parser.add_argument("--directory", type=Path, help="Final day's public api/opportunities.json")
    parser.add_argument("--queries", type=Path, default=ROOT / "config/queries.yaml",
                        help="Query configuration supplying date-bounded recheck windows")
    parser.add_argument("--fail-on-loss", action="store_true",
                        help="Exit 1 for any lost reference selection, direct published page or publishing lead")
    args = parser.parse_args(argv)
    try:
        captures = [json.loads(path.read_text(encoding="utf-8")) for path in args.captures]
        directory = json.loads(args.directory.read_text(encoding="utf-8-sig")) if args.directory else None
        report = replay(captures, windows=load_yaml(args.queries).get("recheck_windows", []), directory=directory)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))
    return int(args.fail_on_loss and report["totals"]["regression"])


if __name__ == "__main__":
    raise SystemExit(main())
