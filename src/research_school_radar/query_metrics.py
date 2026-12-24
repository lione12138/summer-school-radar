"""Attribute distinct discovery pages to query families in private captures."""
from collections import defaultdict

from .discovery_filter import discovery_url_key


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

    The first passing result owns a URL. Rejected-only URLs go to their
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
            if not hit.get("rejection"):
                passing.setdefault(key, label)
        owners.update(passing)
    for query, label in labels.items():
        counts[label]["queries"].add(query)
        if query not in returned:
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
    return {label: {k: len(row[k]) if k in observed else None for k in columns}
            for label, row in counts.items()}
