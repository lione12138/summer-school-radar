"""Live and historical discovery recall on independently checked official calls."""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .evidence import document_key
from .query_metrics import contribution_summary
from .urls import safe_external_url
from .utils import ROOT

DEFAULT_GOLD = Path("benchmarks/discovery-2026-12.json")
HOLDOUT = ROOT / "benchmarks/discovery-holdout-2026-12.json"
REGIONAL = ROOT / "benchmarks/discovery-regional-2026-12.json"
LINKED = ROOT / "benchmarks/discovery-linked-2026-12.json"
WINTER = ROOT / "benchmarks/discovery-winter-2026-12.json"
ASIA = ROOT / "benchmarks/discovery-asia-2026-12.json"
REFERENCE_SETS = {
    "discovery_sample": ("Sample", ROOT / DEFAULT_GOLD),
    "discovery_holdout": ("Holdout", HOLDOUT),
    "discovery_regional": ("Regional", REGIONAL),
    "discovery_linked": ("Linked official pages", LINKED),
    "discovery_winter": ("Winter holdout", WINTER),
    "discovery_asia": ("Asia regression", ASIA),
    "discovery_americas": ("Americas", ROOT / "benchmarks/discovery-americas-2026-12.json"),
    "discovery_europe": ("Europe", ROOT / "benchmarks/discovery-europe-2026-12.json"),
    "discovery_international": ("International field schools", ROOT / "benchmarks/discovery-international-2026-12.json"),
    "discovery_blind": ("Blind holdout", ROOT / "benchmarks/discovery-blind-2026-12.json"),
}


def _document(link: str) -> str:
    """Keep route IDs such as /?content/2964, including queries with no '='."""
    url = safe_external_url(link)
    if not url:
        return ""
    parts = urlsplit(document_key(url))
    if parts.username is not None:
        return ""
    return parts._replace(netloc=parts.netloc.removeprefix("www."), path=parts.path.rstrip("/") or "/").geturl()


def _lookup(aliases: dict, document: str) -> str | None:
    # Resolve the full index before filtering by date. An expired catalogue
    # anchor must not fall back to another edition listed at the page root.
    return aliases.get(document, aliases.get(document.partition("#")[0]))


def _evaluation_start(gold: dict) -> date:
    """A set assembled after a scan can only be tested on later captures."""
    checked = date.fromisoformat(gold["as_of"])
    start = date.fromisoformat(gold.get("evaluation_from", gold["as_of"]))
    if start < checked:
        raise ValueError("Evaluation cannot start before reference checks")
    return start


def _index(gold: dict) -> tuple[dict, dict]:
    reference = _evaluation_start(gold)
    programmes, aliases = {}, {}
    for school in gold["programmes"]:
        key = school["id"]
        if not isinstance(key, str) or not key.strip():
            raise ValueError("Missing reference edition ID")
        deadline, start, end = (date.fromisoformat(school[field]) for field in ("deadline", "start", "end"))
        if key in programmes or not reference <= deadline <= start <= end:
            raise ValueError(f"Duplicate or out-of-window gold edition: {key}")
        programmes[key] = school
        for link in (school["url"], *school.get("aliases", [])):
            url = _document(link)
            parts = urlsplit(url)
            if not url or not (parts.path.strip("/") or parts.query.strip("&=")):
                raise ValueError(f"Expected a specific public programme URL for {key}")
            if aliases.setdefault(url, key) != key:
                raise ValueError("Ambiguous URL shared by two benchmark editions")
    if not programmes:
        raise ValueError("No reference editions")
    return programmes, aliases


def active_references(references: dict, day: date) -> tuple[dict, dict, dict]:
    """Keep all aliases for lookup, including expired anchors on shared pages."""
    samples, active, aliases, seen = {}, {}, {}, set()
    for name, (_, path) in references.items():
        gold = json.loads(path.read_text(encoding="utf-8"))
        editions, addresses = _index(gold)
        if seen.intersection(editions) or aliases.keys() & addresses.keys():
            raise ValueError("Overlapping reference samples")
        seen.update(editions)
        aliases.update(addresses)
        started = _evaluation_start(gold) <= day
        keys = {key for key, row in editions.items() if started and day <= date.fromisoformat(row["deadline"])}
        active.update((key, editions[key]) for key in keys)
        status = "ok" if keys else ("expired" if started else "not_yet_valid")
        samples[name] = (keys, status)
    return samples, active, aliases


def evaluate(gold: dict, capture: dict) -> dict:
    """Replay a historical capture using the complete sample on its reference date.

    Earlier captures tracked URLs before publication, including records
    missing dates. Keep those stage counts comparable across frozen runs.
    """
    programmes, aliases = _index(gold)
    if "evaluation_from" in gold and (
        not capture.get("generated") or date.fromisoformat(capture["generated"]) < _evaluation_start(gold)
    ):
        raise ValueError("Capture predates the holdout evaluation window")
    result = _measure(programmes, aliases, capture, as_of=gold["as_of"], live=False)
    if contribution := contribution_summary([capture]):
        result["provider_contribution"] = contribution
    return result


def _dates(record: dict) -> tuple:
    return record.get("start_date"), record.get("end_date"), record.get("deadline")


def _measure(programmes: dict, aliases: dict, capture: dict, *, as_of: str, live: bool) -> dict:
    """Never infer one stage from another. Partner links can bypass search."""
    downstream = ("fetched", "extracted", "audited", "published")
    # Preserve historical capture schemas. A missing queue is unobserved.
    queue = ("selected",) if isinstance(capture.get("selected_urls"), list) else ()
    stages = ("search", "accepted", *queue, *downstream)
    matched = {stage: set() for stage in stages}
    observed = set()
    mismatch = set()
    if capture.get("results"):
        observed.add("search")
        found_documents = set()
        for hit in capture["results"]:
            document = _document(hit.get("url", ""))
            key = _lookup(aliases, document)
            if key not in programmes:
                continue
            years = re.findall(r"\b20\d{2}\b", str(hit.get("title", "")))
            if live and years and programmes[key]["start"][:4] not in years:
                mismatch.add(key)
                continue
            found_documents.add(document)
            matched["search"].add(key)
        for stage in ("accepted", *queue):
            if stage + "_urls" not in capture:
                continue
            observed.add(stage)
            for url in capture[stage + "_urls"]:
                document = _document(url)
                if live and document not in found_documents:
                    continue
                key = _lookup(aliases, document)
                if key in programmes:
                    matched[stage].add(key)
        if "outcomes" in capture:
            rows = capture["outcomes"]
            for stage in downstream:
                field = "outcome" if stage == "published" else stage
                if not rows or any(field in row for row in rows):
                    observed.add(stage)
    for row in capture.get("outcomes", []):
        final = row.get("resolved_url", row["url"])
        key = _lookup(aliases, _document(final))
        if key not in programmes:
            continue
        school = programmes[key]
        expected = (school["start"], school["end"], school["deadline"])
        fetched = row.get("fetched")
        if "tracks" in row:
            # Page totals describe any sibling. Only a unique matching schedule
            # can identify the benchmark edition and its own downstream stages.
            tracks = [t for t in row["tracks"] if _dates(t) == expected]
            if len(tracks) != 1:
                if fetched and (tracks or not live):
                    matched["fetched"].add(key)
                mismatch.add(key)
                continue
            row = tracks[0]
        actual = _dates(row)
        # URLs can be reused annually. A fetch may have no candidate yet,
        # but an explicitly conflicting edition cannot count as this call.
        if live and any(value and value != target for value, target in zip(actual, expected)):
            mismatch.add(key)
            continue
        if fetched:
            matched["fetched"].add(key)
        if live and actual != expected:
            if row.get("extracted") or row.get("audited") or row.get("outcome") == "published":
                mismatch.add(key)
            continue
        for stage in ("extracted", "audited"):
            if row.get(stage):
                matched[stage].add(key)
        if row.get("outcome") == "published":
            if actual == expected:
                matched["published"].add(key)
            else:
                mismatch.add(key)

    size = len(programmes)
    return {
        "as_of": as_of, "scan_date": capture.get("generated"), "sample_size": size,
        "hits": {s: len(matched[s]) if s in observed else None for s in stages},
        "recall": {s: round(len(matched[s]) / size, 4) if s in observed else None for s in stages},
        "matches": {s: sorted(matched[s]) for s in stages if s in observed},
        "misses": {s: sorted(set(programmes) - matched[s]) for s in stages if s in observed},
        "edition_mismatch": sorted(mismatch),
    }


def score_capture(capture: dict, *, scan_date: str, discovery: dict, reference: Path | None = None) -> dict:
    """Score a matching, completed discovery run against a still-open sample.

    Keep missing observations distinct from a real search that missed every
    reference edition. Benchmark availability must not block a healthy scan.
    """
    reference = reference or ROOT / DEFAULT_GOLD
    try:
        gold = json.loads(reference.read_text(encoding="utf-8"))
        programmes, aliases = _index(gold)
        start = _evaluation_start(gold)
        deadlines = {key: date.fromisoformat(row["deadline"]) for key, row in programmes.items()}
    except FileNotFoundError:
        return {"status": "missing_reference"}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"status": "invalid_reference"}

    window = {"as_of": gold["as_of"], "reference_size": len(programmes)}
    if "evaluation_from" in gold:
        window["evaluation_from"] = start.isoformat()
    try:
        day = date.fromisoformat(scan_date)
    except (TypeError, ValueError):
        return {**window, "status": "invalid_scan_date"}
    # valid_until is the last day with this denominator, inclusive.
    active = {key: row for key, row in programmes.items() if day <= deadlines[key]}
    window.update(scan_date=scan_date, sample_size=len(active) if day >= start else 0,
                  excluded_expired=len(programmes) - len(active),
                  valid_until=min((deadlines[k] for k in active), default=max(deadlines.values())).isoformat())
    if day < start or not active:
        return {**window, "status": "not_yet_valid" if day < start else "expired"}
    if not capture:
        return {**window, "status": "missing_capture"}
    if not isinstance(capture, dict) or not all(
        isinstance(capture.get(key), list) for key in ("results", "accepted_urls", "outcomes")
    ):
        return {**window, "status": "incomplete_capture"}
    if (capture.get("generated") != scan_date or capture.get("query_round") is None
            or capture["query_round"] != discovery.get("query_round")
            or len(capture["results"]) != discovery.get("results")):
        return {**window, "status": "capture_mismatch"}
    if ((capture.get("queries") == [] and not capture.get("resolution_queries"))
            or (discovery.get("queries") == 0 and not discovery.get("official_resolution_queries"))):
        return {**window, "status": "no_queries"}
    if not any(isinstance(hit, dict) and _document(hit.get("url", "")) for hit in capture["results"]):
        return {**window, "status": "no_search_results"}
    try:
        result = _measure(active, aliases, capture, as_of=gold["as_of"], live=True)
        return {**window, "status": "ok", **result}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {**window, "status": "incomplete_capture"}


def public_sample(sample: dict) -> dict:
    """Only aggregate measurements belong in the publishable scan manifest."""
    fields = ("status", "as_of", "evaluation_from", "valid_until", "reference_size", "sample_size", "excluded_expired",
              "scan_date", "hits", "recall")
    return {key: sample[key] for key in fields if key in sample}


def evaluate_rotation(gold: dict, captures: list[dict]) -> dict:
    """Compare consecutive scans on the same open calls, counting each edition once."""
    programmes, aliases = _index(gold)
    if not captures:
        raise ValueError("Expected at least one capture")
    reports = sorted(captures, key=lambda c: date.fromisoformat(c["generated"]))
    days = [c["generated"] for c in reports]
    rounds = [c.get("query_round") for c in reports]
    if (len(set(days)) != len(days) or not all(isinstance(n, int) for n in rounds)
            or any(b != a + 1 for a, b in zip(rounds, rounds[1:]))):
        raise ValueError("Expected distinct scan days and consecutive discovery rounds")
    if date.fromisoformat(days[0]) < _evaluation_start(gold) or not all(c.get("results") for c in reports):
        raise ValueError("Expected non-empty captures within the reference window")
    active = {key: row for key, row in programmes.items() if row["deadline"] >= days[-1]}
    if not active:
        raise ValueError("No reference editions open for the whole rotation")
    scores = [_measure(active, aliases, c, as_of=gold["as_of"], live=True) for c in reports]
    hits = {}
    for stage in ("search", "accepted", "selected", "fetched", "extracted", "audited", "published"):
        # A partially observed funnel cannot be compared with a complete rotation.
        if not all(stage in score["matches"] for score in scores):
            hits[stage] = None
            continue
        hits[stage] = len({key for score in scores for key in score["matches"][stage]})
    return {
        "days": days, "rounds": rounds, "sample_size": len(active),
        "excluded_expired": len(programmes) - len(active), "hits": hits,
        "recall": {s: None if n is None else round(n / len(active), 4) for s, n in hits.items()},
        "per_scan": [score["hits"] for score in scores],
        "provider_contribution": contribution_summary(reports),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", type=Path, help="A private YYYY-MM-DD.discovery.json report")
    mode.add_argument("--rotation", type=Path, nargs="+", help="Consecutive private discovery reports")
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    args = parser.parse_args()
    gold = json.loads(args.gold.read_text(encoding="utf-8"))
    if args.rotation:
        result = evaluate_rotation(gold, [json.loads(p.read_text(encoding="utf-8")) for p in args.rotation])
    else:
        result = evaluate(gold, json.loads(args.capture.read_text(encoding="utf-8")))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
