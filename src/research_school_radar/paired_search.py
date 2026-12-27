"""Compare matched queries offline. Only --collect initiates a bounded live experiment."""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import date
import json
from pathlib import Path
from time import sleep

from .discovery_benchmark import REFERENCE_SETS, _document, _index, _measure
from .discovery_filter import discovery_url_key, filter_discovery_results
from .empty_source_recovery import DISCOVERY_BUDGET, RECOVERY_BUDGET, discovery_round, grouped_query_plan
from .search import BRAVE_REQUEST_INTERVAL_SECONDS, SearchResult, _api_key, run_discovery_queries, run_refinement_queries
from .utils import ROOT, load_yaml


def _queries(rows: list, provider: str) -> dict[str, list[SearchResult] | None]:
    """None means the request failed. An empty list is an observed response."""
    if not isinstance(rows, list):
        raise ValueError("Expected a list of query captures")
    queries = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("provider") != provider:
            raise ValueError("Unexpected search provider")
        query, failed, count, results = (row.get(k) for k in ("query", "failed", "count", "results"))
        if not isinstance(query, str) or not query.strip() or query in queries:
            raise ValueError("Missing or repeated query")
        if (type(failed) is not bool or not isinstance(results, list) or type(count) is not int
                or count != len(results) or (failed and count)):
            raise ValueError("Inconsistent request status or result count")
        hits = []
        for position, item in enumerate(results, 1):
            if (not isinstance(item, dict) or item.get("provider") != provider or item.get("query") != query
                    or type(item.get("position")) is not int or item["position"] != position
                    or any(not isinstance(item.get(k), str) for k in ("title", "url", "snippet"))
                    or not _document(item["url"])):
                raise ValueError("Invalid result, provider, query or rank")
            hits.append(SearchResult(item["title"], item["url"], item["snippet"], query, provider, position))
        queries[query] = None if failed else hits
    return queries


def _references(references: dict, day: date) -> tuple[dict, dict, dict]:
    """Keep all aliases for lookup, including expired anchors on shared pages."""
    samples, active, aliases, seen = {}, {}, {}, set()
    for name, (_, path) in references.items():
        gold = json.loads(path.read_text(encoding="utf-8"))
        editions, addresses = _index(gold)
        if seen.intersection(editions) or aliases.keys() & addresses.keys():
            raise ValueError("Overlapping reference samples")
        seen.update(editions)
        aliases.update(addresses)
        started = date.fromisoformat(gold["as_of"]) <= day
        keys = {key for key, row in editions.items() if started and day <= date.fromisoformat(row["deadline"])}
        active.update((key, editions[key]) for key in keys)
        status = "ok" if keys else ("expired" if started else "not_yet_valid")
        samples[name] = (keys, status)
    return samples, active, aliases


def _overlap(a: set, b: set) -> dict[str, int]:
    return {"serper": len(a), "brave": len(b), "shared": len(a & b),
            "serper_only": len(a - b), "brave_only": len(b - a), "union": len(a | b)}


def _counts(keys: set, hits: dict, status: str) -> dict:
    if status == "ok" and not hits:
        status = "no_paired_queries"
    result = {"status": status, "sample_size": len(keys), "search": None, "accepted": None}
    if status == "ok":
        for stage in ("search", "accepted"):
            a = hits["serper"][stage] & keys
            b = hits["brave"][stage] & keys
            result[stage] = _overlap(a, b)
    return result


def _score_hits(raw, day, active, aliases):
    accepted = filter_discovery_results(raw, today=day).accepted
    hits = {}
    # Re-match retained titles. A rejected current-year result must not lend
    # its date to a different hit on the same reused URL.
    for stage, results in (("search", raw), ("accepted", accepted)):
        hits[stage] = set()
        if results and active:
            capture = {"results": [{"title": h.title, "url": h.url} for h in results]}
            score = _measure(active, aliases, capture, as_of=day.isoformat(), live=True)
            hits[stage].update(score["matches"]["search"])
    return accepted, hits


def compare_wordings(pairs: list, *, day: date, depth: int, references=REFERENCE_SETS) -> dict:
    """Compare two phrasings per slot on one engine. Never combine unrelated scan rounds."""
    if type(depth) is not int or depth < 1 or not isinstance(pairs, list) or not pairs:
        raise ValueError("Expected paired captures and a positive depth")
    _, active, aliases = _references(references, day)
    seen = set()
    usable = []
    for pair in pairs:
        provider = pair["provider"]
        if provider not in {"brave", "serper"} or pair["old"] == pair["new"]:
            raise ValueError("Expected distinct queries on the same provider")
        arms = {}
        for arm in ("old", "new"):
            query, results = pair[arm], pair[arm + "_hits"]
            if (provider, query) in seen:
                raise ValueError("Repeated capture")
            seen.add((provider, query))
            capture = dict(query=query, provider=provider, failed=pair[arm + "_failed"],
                           count=len(results), results=results)
            arms[arm] = _queries([capture], provider)[query]
        if all(rows is not None for rows in arms.values()):
            usable.append((provider, arms))

    def summary(entries):
        result = {"pairs": len(entries)}
        for arm in ("old", "new"):
            raw = [h for _, pair in entries for h in pair[arm][:depth]]
            accepted, hits = _score_hits(raw, day, active, aliases)
            result[arm] = {
                "results": len(raw), "accepted": len(accepted),
                "search_hits": len(hits["search"]) if active and entries else None,
                "accepted_hits": len(hits["accepted"]) if active and entries else None,
            }
        return result

    return {
        "day": day.isoformat(), "depth": depth, "sample_size": len(active),
        "excluded_pairs": len(pairs) - len(usable), "total": summary(usable),
        "providers": {name: summary([row for row in usable if row[0] == name]) for name in ("brave", "serper")},
    }


def compare(serper: list, brave: list, *, day: date, depth: int, references=REFERENCE_SETS) -> dict:
    """Count active editions across successful query pairs, including zero-result responses."""
    if type(depth) is not int or depth < 1:
        raise ValueError("Expected a positive search depth")
    sources = {"serper": _queries(serper, "serper"), "brave": _queries(brave, "brave")}
    queries = sources["serper"].keys() | sources["brave"].keys()
    paired = sorted(q for q in queries if all(rows.get(q) is not None for rows in sources.values()))
    samples, active, aliases = _references(references, day)
    result_counts, hits, urls = {}, {}, {}
    if paired:
        for provider, rows in sources.items():
            raw = [hit for q in paired for hit in rows[q][:depth]]
            accepted, hits[provider] = _score_hits(raw, day, active, aliases)
            urls[provider] = {discovery_url_key(hit.url) for hit in accepted}
            result_counts[provider] = {"search": len(raw), "accepted": len(accepted)}
    return {
        "day": day.isoformat(), "depth": depth, "paired_queries": len(paired),
        "excluded_queries": len(queries) - len(paired), "result_counts": result_counts or None,
        "accepted_url_counts": _overlap(urls["serper"], urls["brave"]) if paired else None,
        "total": _counts(set(active), hits, "ok" if active else "no_active_sample"),
        "samples": {name: _counts(keys, hits, status) for name, (keys, status) in samples.items()},
    }


def collect_pair(root: Path, day: date, depth: int) -> tuple[list, list]:
    """Manual experiment only. Use the next production round, never the benchmark as a query source."""
    if not 1 <= depth <= 5:
        raise ValueError("Expected a depth of 1–5")
    if not (_api_key("BRAVE_SEARCH_API_KEY") and (_api_key("SERPER_API_KEY") or _api_key("SERPER_SEARCH_API_KEY"))):
        raise ValueError("Both providers must be configured")
    groups = load_yaml(root / "config/queries.yaml")["queries"]
    previous = json.loads((root / "data/latest_scan_manifest.json").read_text(encoding="utf-8-sig"))
    plan = grouped_query_plan(groups, today=day, round_number=discovery_round(previous),
                              limit=DISCOVERY_BUDGET - RECOVERY_BUDGET)
    # One per family and two further calls from the end of this round.
    first = {}
    for query, family in plan.items():
        first.setdefault(family, query)
    queries = list(dict.fromkeys([*first.values(), *list(plan)[-2:]]))[:DISCOVERY_BUDGET // 2]
    if not queries:
        raise ValueError("No paired queries")
    folder = root / "logs" / "paired-search" / day.isoformat()
    folder.mkdir(parents=True, exist_ok=False)
    runs = {}
    for provider, request in (("brave", run_refinement_queries), ("serper", run_discovery_queries)):
        runs[provider] = rows = []
        for index, query in enumerate(queries):
            if index and provider == "brave":
                sleep(BRAVE_REQUEST_INTERVAL_SECONDS)
            results, errors = request([query], max_results_per_query=depth)
            if any(hit.provider != provider for hit in results):
                raise ValueError("Unexpected provider fallback")
            rows.append(dict(query=query, provider=provider, failed=bool(errors), count=len(results),
                             results=[asdict(hit) for hit in results]))
        (folder / f"{provider}.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return runs["serper"], runs["brave"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serper", type=Path)
    parser.add_argument("--brave", type=Path)
    parser.add_argument("--wordings", type=Path, help="Offline comparison of same-provider query pairs")
    parser.add_argument("--day")
    parser.add_argument("--collect", action="store_true", help="Use both APIs for at most 12 paired queries today")
    parser.add_argument("--depth", required=True)
    args = parser.parse_args()
    try:
        if args.wordings:
            if not args.day or args.serper or args.brave or args.collect:
                parser.error("--wordings requires --day, --depth and no provider or collection flags")
            pairs = json.loads(args.wordings.read_text(encoding="utf-8-sig"))
            print(json.dumps(compare_wordings(pairs, day=date.fromisoformat(args.day), depth=int(args.depth)), indent=2))
            return
        if args.collect:
            if args.day or args.serper or args.brave:
                parser.error("--collect cannot be combined with replay files or a historical date")
            day = date.today()
            data = collect_pair(ROOT, day, int(args.depth))
        else:
            if not (args.serper and args.brave and args.day):
                parser.error("Offline replay requires --serper, --brave and --day")
            day = date.fromisoformat(args.day)
            data = [json.loads(path.read_text(encoding="utf-8-sig")) for path in (args.serper, args.brave)]
        report = compare(*data, day=day, depth=int(args.depth))
    except FileExistsError:
        parser.error("A private capture already exists for today. Replay the existing files.")
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        parser.error("Check capture files, reference samples, ISO date and search depth.")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
