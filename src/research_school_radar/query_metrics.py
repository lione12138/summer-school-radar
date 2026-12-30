"""Attribute distinct discovery pages to query families in private captures."""
from collections import defaultdict
from datetime import date
import re

from .candidate_io import candidate_from_mapping
from .discovery_filter import discovery_rejection_reason, discovery_url_key
from .programme_catalog import programme_identity
from .publication import is_display_candidate
from .run_date import evaluation_date
from .search import SearchResult
from .utils import content_hash


def capture_results(results: list[SearchResult], retained: list[SearchResult], routes: dict[str, str],
                    families: dict[str, str], year: int) -> dict:
    """Record rank and attribution in the private capture. Search snippets stay out."""
    owners = {hit.url: hit for hit in retained}
    providers = routes.copy()
    providers.update((hit.query, hit.provider) for hit in results if hit.provider)
    # Resolution and source recovery use Serper whenever configured.
    default = "serper" if "serper" in providers.values() else next(iter(providers.values()), "unavailable")
    for query in families:
        providers.setdefault(query, default)
    return {
        "query_providers": providers,
        "results": [
            {"url": hit.url, "title": hit.title, "query": hit.query, "provider": hit.provider,
             "position": hit.position, "retained": owners.get(hit.url) is hit,
             "rejection": discovery_rejection_reason(hit, current_year=year)}
            for hit in results
        ],
    }


def _key(url: str) -> str:
    # Rejected search results can contain syntactically invalid URLs.
    if not isinstance(url, str) or not url.strip():
        return ""
    try:
        return discovery_url_key(url)
    except ValueError:
        return ""


def query_metrics(capture: dict, families: dict[str, str]) -> dict:
    """Count each page once per stage, and unobserved stages as None.

    The retained result owns a URL. Old captures use the first passing
    result instead. Rejected-only URLs go to their
    first query. A duplicate hit still means the query returned a result.
    Post-fetch stages count final destinations, including one-hop leads.
    No input from the separate recheck queue enters the search counts.
    """
    resolutions = capture.get("resolution_queries") or []
    queries = [*(capture.get("queries") or []), *resolutions]
    labels = {q: families.get(q, "resolution" if q in resolutions else "other") for q in queries}
    if not labels:
        labels = dict(families)
    counts = defaultdict(lambda: defaultdict(set))
    observed = {"queries"}
    execution = capture.get("query_execution") or {}
    if execution:
        observed.update(("failed_queries", "skipped_queries"))
    returned = set()
    owners = {}
    passing = {}
    if isinstance(capture.get("results"), list):
        observed.update(("results", "empty_queries"))
        for hit in capture["results"]:
            query = hit.get("query")
            key = _key(hit.get("url", ""))
            if not query or not key:
                continue
            returned.add(query)
            label = labels.setdefault(query, families.get(query, "other"))
            owners.setdefault(key, label)
            if not hit.get("rejection") and hit.get("retained", True):
                passing.setdefault(key, label)
        owners.update(passing)
    for query, label in labels.items():
        counts[label]["queries"].add(query)
        if execution.get(query) in {"failed", "skipped"}:
            counts[label][execution[query] + "_queries"].add(query)
        elif query not in returned:
            counts[label]["empty_queries"].add(query)
    for key, label in owners.items():
        counts[label]["results"].add(key)
    for stage in ("accepted", "selected"):
        urls = capture.get(stage + "_urls")
        if "results" in observed and isinstance(urls, list):
            observed.add(stage)
            for key in map(_key, urls):
                if key in owners:
                    counts[owners[key]][stage].add(key)

    outcomes = capture.get("outcomes")
    fields = ("fetched", "extracted", "audited")
    if "results" in observed and isinstance(outcomes, list):
        for field in (*fields, "outcome"):
            if not outcomes or any(field in row for row in outcomes):
                observed.add("published" if field == "outcome" else field)
        # A partner link may name the final URL of a redirected search hit.
        # Resolve all direct hits first, irrespective of capture row order.
        destinations = {}
        for row in sorted(outcomes, key=lambda r: bool(r.get("linked_from"))):
            key = _key(row.get("url", ""))
            final = _key(row.get("resolved_url") or key)
            parent = _key(row.get("linked_from", ""))
            label = destinations.get(parent) if parent else owners.get(key)
            if not label or not final or row.get("fetched") is False:
                continue
            label = destinations.setdefault(final, label)
            if not parent:
                destinations.setdefault(key, label)
            for field in fields:
                if row.get(field):
                    counts[label][field].add(final)
            if row.get("outcome") == "published":
                counts[label]["published"].add(final)

    columns = ("queries", "empty_queries", "results", "accepted", "selected", *fields, "published")
    if execution:
        columns += ("failed_queries", "skipped_queries")
    return {label: {k: len(row[k]) if k in observed else None for k in columns}
            for label, row in counts.items()}


def variant_performance(captures: list[dict]) -> list[dict]:
    """Monitor live queries by cohort, wording pair and engine without exporting query text.

    These are observations from different scans. Failed and skipped requests
    never contribute a zero, and only complete calls can measure page yield.
    """
    grouped = defaultdict(lambda: [[], []])
    stages = ("results", "accepted", "selected", "fetched", "extracted", "audited", "published")
    for capture in captures:
        variants = capture.get("query_variants")
        if not variants:
            continue
        queries = capture["queries"]
        counts = query_metrics(capture, {q: q for q in queries})
        for query, trial in variants.items():
            if query not in queries or capture.get("query_execution", {}).get(query) != "ok":
                continue
            owner = capture.get("query_providers", {}).get(query)
            if owner not in ("brave", "serper"):
                continue
            slot, pair, arm = trial["slot"], trial["pair"], trial["arm"]
            if (not re.fullmatch(r"[a-z0-9_]+:[1-9][0-9]*", slot)
                    or not re.fullmatch(r"[0-9a-f]{16}", pair) or type(arm) is not int or arm not in (0, 1)):
                raise ValueError("Invalid discovery variant")
            row = counts[query]
            if all(row.get(key) is not None for key in stages):
                grouped[owner, slot, pair][arm].append(row)

    def summary(rows):
        if not rows:
            return None
        return {"queries": len(rows), **{key: sum(row[key] for row in rows) for key in stages}}

    return [
        {"provider": owner, "slot": slot, "pair": pair, "first": summary(first),
         "second": summary(second), "both_observed": bool(first and second)}
        for (owner, slot, pair), (first, second) in sorted(grouped.items())
    ]


def _edition(row) -> str:
    # A changed deadline or a moved call should not earn another discovery.
    # A structured track ID still wins over a shared programme and calendar.
    programme = programme_identity(row) if row.organizer or row.programme_key else _key(row.source_url)
    return content_hash(row.identity_key.strip() or f"{programme}|{row.start_date}|{row.end_date}")[:24]


def _adjacent_full_scan(manifest: dict | None, day: date, query_round: int | None) -> bool:
    """A same-day timestamp alone cannot order a retry and a completed scan."""
    if (not isinstance(manifest, dict) or manifest.get("mode") != "full" or manifest.get("healthy") is not True
            or manifest.get("generated") != day.isoformat() or type(query_round) is not int):
        return False
    ai = manifest.get("ai")
    if (not isinstance(ai, dict) or ai.get("broad_discovery_enabled", True) is not True
            or ai.get("llm_extraction_enabled", True) is not True):
        return False
    discovery = ai.get("broad_discovery")
    previous = discovery.get("query_round") if isinstance(discovery, dict) else None
    return type(previous) is int and previous > 0 and previous + 1 == query_round


def _prior_eligible(snapshot: dict, day: date, *, previous_manifest=None, query_round=None) -> list[str] | None:
    """Compare against the prior eligible display pool, never the scanner pool."""
    from .record_audit import reviewed_facts
    from .snapshot_validation import SnapshotValidationError, validate_audit_scope

    try:
        previous = date.fromisoformat(snapshot["generated"])
        if previous > day or not isinstance(snapshot["opportunities"], list):
            return None
        proof = snapshot.get("publication_audit")
        if "publication_audit" in snapshot:
            validate_audit_scope(proof)
            approved = set(proof.get("approved", [])) | set(proof.get("legacy_public", []))
        if previous == day and (
            not snapshot["opportunities"] or not proof or "approved" not in proof
            or not _adjacent_full_scan(previous_manifest, day, query_round)
        ):
            return None
        with evaluation_date(previous):
            rows = (candidate_from_mapping(r) for r in snapshot["opportunities"])
            return sorted({_edition(r) for r in rows if is_display_candidate(r)
                           and (proof is None or reviewed_facts(r) in approved)})
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, SnapshotValidationError):
        return None


def provider_contribution(capture: dict, eligible: list, previous: dict, *, previous_manifest=None) -> dict | None:
    """Record a private, replayable set of reached editions after publication gates.

    Query metrics assign one URL owner. For marginal coverage, keep *every*
    provider with a passing hit on the fetched path, including tracking aliases.
    """
    hits, outcomes = capture.get("results"), capture.get("outcomes")
    if (not hits or not isinstance(outcomes, list) or any(not o.get("outcome") for o in outcomes)
            or set(capture.get("accepted_urls", [])) - {o.get("url") for o in outcomes}):
        return None
    providers = defaultdict(set)
    observed = set()
    for hit in hits:
        owner = hit.get("provider") or capture.get("query_providers", {}).get(hit.get("query"))
        if owner not in {"serper", "brave"}:
            return None
        observed.add(owner)
        if not hit.get("rejection"):
            providers[_key(hit["url"])].add(owner)
    reached = defaultdict(set)
    for row in sorted(outcomes, key=lambda r: bool(r.get("linked_from"))):
        if not row.get("fetched"):
            continue
        url = _key(row["url"])
        final = _key(row.get("resolved_url") or url)
        path = reached[_key(row["linked_from"])] if row.get("linked_from") else providers[url]
        reached[url].update(path)
        reached[final].update(path)
    published = {_key(o.get("resolved_url") or o["url"]) for o in outcomes if o["outcome"] == "published"}
    day = date.fromisoformat(capture["generated"])
    editions = defaultdict(set)
    matched = set()
    with evaluation_date(day):
        for record in eligible:
            url = _key(record.source_url)
            if url in published and record.source_layer == "discovery" and is_display_candidate(record):
                matched.add(url)
                editions[_edition(record)].update(reached[url])
    if published != matched or not all(editions.values()):
        return None
    prior = _prior_eligible(previous, day, previous_manifest=previous_manifest, query_round=capture.get("query_round"))
    return {"observed": sorted(observed), "prior": prior,
            "prior_date": previous["generated"] if prior is not None else None,
            "editions": {key: sorted(owners) for key, owners in editions.items()}}


def contribution_summary(captures: list[dict]) -> dict | None:
    """Combine consecutive captures in chronological order without summing repeats."""
    if not captures:
        return None
    reached, observed, prior, new = defaultdict(set), set(), set(), set()
    baseline = True
    for index, capture in enumerate(captures):
        part = capture.get("provider_contribution")
        if (not isinstance(part, dict) or not isinstance(part.get("editions"), dict)
                or not isinstance(part.get("observed"), list) or not part["observed"]
                or any(p not in ("brave", "serper") for p in part["observed"])):
            return None
        observed.update(part["observed"])
        baseline = baseline and isinstance(part.get("prior"), list) and all(
            isinstance(key, str) for key in part["prior"]
        ) and (index == 0 or part.get("prior_date") == captures[index - 1]["generated"])
        if baseline:
            prior.update(part["prior"])
        for key, names in part["editions"].items():
            if not isinstance(names, list) or not names or any(n not in part["observed"] for n in names):
                return None
            if key not in reached and key not in prior:
                new.add(key)
            reached[key].update(names)

    def count(keys):
        return len(keys) if baseline else None

    sole = {key for key, names in reached.items() if len(names) == 1}
    totals = {}
    for name in sorted(observed):
        keys = {key for key, names in reached.items() if name in names}
        totals[name] = {"eligible": len(keys), "new": count(keys & new), "exclusive_new": count(keys & new & sole)}
    return {"eligible": len(reached), "known": count(reached.keys() - new), "new": count(new),
            "shared_new": count(new - sole), "providers": totals}


def search_edition_metrics(capture: dict) -> dict[str, int]:
    """Expose edition totals only. The manifest cannot distinguish an unknown count from zero."""
    summary = contribution_summary([capture])
    if not summary:
        return {}
    return {f"search_{key}_editions": summary[key] for key in ("eligible", "new", "known")
            if summary[key] is not None}
