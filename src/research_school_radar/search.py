from __future__ import annotations

import os
import re
import time
from collections import Counter
from dataclasses import dataclass
from urllib.parse import urlsplit

import requests

from .search_usage import search_session, search_usage


BRAVE_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
SERPER_ENDPOINT = "https://google.serper.dev/search"
RESOLUTION_BUDGET = 8
TOPIC_DEPTH = 10
# The Brave Search free plan allows roughly one request per second.
BRAVE_REQUEST_INTERVAL_SECONDS = 1.1


@dataclass(slots=True)
class SearchResult:
    title: str
    url: str
    snippet: str
    query: str
    provider: str = ""
    position: int = 0


def serper_configured() -> bool:
    return bool(_api_key("SERPER_API_KEY") or _api_key("SERPER_SEARCH_API_KEY"))


def primary_engines() -> tuple[str, ...]:
    """Decide the rotation from the engines available before any billable request."""
    serper = serper_configured()
    brave = not search_usage().brave_quota and bool(_api_key("BRAVE_SEARCH_API_KEY"))
    return tuple(name for name, available in (("serper", serper), ("brave", brave)) if available)


def primary_routes(plan: dict[str, str], regions: list[str], round_number: int,
                   *, engines: tuple[str, ...] | None = None) -> dict[str, str]:
    """Split core pairs within each family and swap engines on the next four-scan cycle."""
    engines = primary_engines() if engines is None else engines
    default = engines[0] if engines else "unavailable"
    routes = dict.fromkeys(plan, default)
    if len(engines) == 2:
        offsets = Counter()
        # Keep regional scopes intact. Also alternate unscoped calls rather
        # than sending every research topic to the same index forever.
        for query, family in plan.items():
            if family in regions or not query.startswith("site:"):
                if offsets[family] % 2 == ((round_number - 1) // 4) % 2:
                    routes[query] = "brave"
                offsets[family] += 1
    return routes


@search_session()
def run_primary_queries(routes: dict[str, str]) -> tuple[list[SearchResult], list[str]]:
    """A query has one owner. A request failure cannot trigger billable fan-out."""
    if not routes:
        return [], []
    if "unavailable" in routes.values():
        return run_discovery_queries(list(routes))
    if set(routes.values()) == {"brave"}:
        # One batch keeps the pause between requests, including in fallback mode.
        hits, errors = run_refinement_queries(list(routes))
        if not serper_configured():
            errors.insert(0, "Discovery used Brave fallback: SERPER_API_KEY is not set.")
        return hits, errors
    results, errors = [], []
    # Brave topics and regional searches share one rate-limited batch.
    for provider, scoped, depth in (("serper", False, TOPIC_DEPTH), ("serper", True, 5), ("brave", None, 5)):
        batch = [q for q, owner in routes.items() if owner == provider
                 and (scoped is None or q.startswith("site:") == scoped)]
        if batch:
            search = run_refinement_queries if provider == "brave" else run_discovery_queries
            hits, warnings = search(batch, max_results_per_query=depth)
            results.extend(hits)
            errors.extend(warnings)
    # Restore the configured interleaving for deduplication and page selection.
    order = {q: i for i, q in enumerate(routes)}
    results.sort(key=lambda hit: order[hit.query])
    return results, errors


def run_discovery_queries(queries: list[str], max_results_per_query: int = 5) -> tuple[list[SearchResult], list[str]]:
    """Run broad, explicitly requested discovery against Serper's Google index.

    Discovery is never enabled by a normal scan. Callers must opt in with the
    CLI discovery flag, and downstream extraction/filtering still applies.
    """
    api_key = _api_key("SERPER_API_KEY") or _api_key("SERPER_SEARCH_API_KEY")
    if not api_key:
        if not search_usage().brave_quota and _api_key("BRAVE_SEARCH_API_KEY"):
            results, errors = run_refinement_queries(queries, max_results_per_query)
            return results, ["Discovery used Brave fallback: SERPER_API_KEY is not set.", *errors]
        usage = search_usage()
        for query in queries:
            usage.record("unavailable", query, "skipped")
        return [], [
            "Broad discovery skipped: SERPER_API_KEY is not set."
        ]

    return _run_batch("serper", api_key, queries, max_results_per_query)


def run_refinement_queries(
    queries: list[str], max_results_per_query: int = 5
) -> tuple[list[SearchResult], list[str]]:
    """Run precise same-domain follow-up searches through Brave Search."""
    api_key = _api_key("BRAVE_SEARCH_API_KEY")
    if not api_key:
        usage = search_usage()
        for query in queries:
            usage.record("brave", query, "skipped")
        return [], ["Controlled refinement skipped: BRAVE_SEARCH_API_KEY is not set."]
    return _run_batch("brave", api_key, queries, max_results_per_query)


def _search_page(provider: str, key: str, query: str, depth: int) -> list[SearchResult]:
    if provider == "brave":
        response = requests.get(
            BRAVE_ENDPOINT, headers={"X-Subscription-Token": key, "Accept": "application/json"},
            params={"q": query, "count": depth, "extra_snippets": "true", "safesearch": "strict"},
            timeout=20, allow_redirects=False,
        )
        url_key, snippet_key = "url", "description"
    else:
        response = requests.post(
            SERPER_ENDPOINT, headers={"X-API-KEY": key, "Content-Type": "application/json"},
            json={"q": query, "num": depth}, timeout=20, allow_redirects=False,
        )
        url_key, snippet_key = "link", "snippet"
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or "error" in payload or response.is_redirect:
        raise ValueError("Invalid search response")
    if provider == "brave":
        web = payload.get("web", {})
        rows = web.get("results", []) if isinstance(web, dict) else None
    else:
        rows = payload.get("organic")
    if not isinstance(rows, list):
        raise ValueError("Invalid search results")
    hits = []
    for position, row in enumerate(rows[:depth], 1):
        if not isinstance(row, dict) or not all(
            isinstance(row.get(field, ""), str) for field in ("title", url_key, snippet_key)
        ):
            raise ValueError("Malformed search result")
        hits.append(SearchResult(row.get("title", ""), row.get(url_key, ""), row.get(snippet_key, ""),
                                 query, provider, position))
    return hits


def _run_batch(provider: str, key: str, queries: list[str], depth: int) -> tuple[list[SearchResult], list[str]]:
    usage = search_usage()
    results: list[SearchResult] = []
    errors: list[str] = []
    label = "Refinement" if provider == "brave" else "Broad discovery"
    for index, query in enumerate(queries):
        if provider in usage.stopped:
            for skipped in queries[index:]:
                usage.record(provider, skipped, "skipped")
            errors.append(f"{provider} suspended for this scan after HTTP {usage.stopped[provider]}. "
                          f"Skipped {len(queries) - index} queries.")
            break
        if index and provider == "brave":
            time.sleep(BRAVE_REQUEST_INTERVAL_SECONDS)
        try:
            results.extend(_search_page(provider, key, query, depth))
        except (requests.RequestException, ValueError) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            usage.record(provider, query, "failed", status)
            # Provider messages and exception strings may include account data.
            reason = f"HTTP {status}" if status else type(exc).__name__
            errors.append(f"{label} query failed for {query!r}: {reason}")
        else:
            usage.record(provider, query, "ok")
    return results, errors


def official_resolution_queries(leads: list[SearchResult], limit: int = RESOLUTION_BUDGET) -> list[str]:
    """Turn lead-only collection results into searches for canonical pages."""
    queries: list[str] = []
    seen: set[str] = set()
    for lead in leads:
        if len(queries) >= limit:
            break
        title = " ".join(re.sub(r"<[^>]+>", "", lead.title).split()).strip(" -–—|")
        title = re.split(r"\s+(?:[-–—|] |\((?:fully )?funded)", title, maxsplit=1, flags=re.I)[0]
        # Search the project name, not an exact copy of the syndicator's
        # headline. Keep the year outside the phrase so word order can vary.
        title = re.sub(r"^call for applications:\s*", "", title, flags=re.I)
        match = re.match(r"(.{6,100}?)\s+(20\d\d)\b(?! from )(.+)", title)
        if match:
            title = " ".join(match.group(1, 2))
        if not title:
            continue
        if match or title != lead.title.strip():
            query = f'{title[:110]} application -site:{urlsplit(lead.url).hostname}'
        else:
            query = f'"{title[:140]}" official university institute application'
        if title.casefold() in seen:
            continue
        seen.add(title.casefold())
        queries.append(query)
    return queries


def _api_key(name: str) -> str:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    return str(os.getenv(name) or "").strip()
