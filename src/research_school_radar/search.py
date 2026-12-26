from __future__ import annotations

import os
import re
import time
from collections import Counter
from dataclasses import dataclass
from urllib.parse import urlsplit

import requests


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


def primary_routes(plan: dict[str, str], regions: list[str], round_number: int) -> dict[str, str]:
    """Split core pairs within each family and swap engines on the next four-scan cycle."""
    serper = bool(_api_key("SERPER_API_KEY") or _api_key("SERPER_SEARCH_API_KEY"))
    brave = bool(_api_key("BRAVE_SEARCH_API_KEY"))
    default = "serper" if serper else "brave" if brave else "unavailable"
    routes = dict.fromkeys(plan, default)
    if serper and brave:
        offsets = Counter()
        # Keep regional scopes intact. Also alternate unscoped calls rather
        # than sending every research topic to the same index forever.
        for query, family in plan.items():
            if family in regions or not query.startswith("site:"):
                if offsets[family] % 2 == ((round_number - 1) // 4) % 2:
                    routes[query] = "brave"
                offsets[family] += 1
    return routes


def run_primary_queries(routes: dict[str, str]) -> tuple[list[SearchResult], list[str]]:
    """A query has one owner. A request failure cannot trigger billable fan-out."""
    if not routes:
        return [], []
    if "unavailable" in routes.values():
        return run_discovery_queries(list(routes))
    if set(routes.values()) == {"brave"}:
        # One batch keeps the pause between requests, including in fallback mode.
        hits, errors = run_refinement_queries(list(routes))
        if not (_api_key("SERPER_API_KEY") or _api_key("SERPER_SEARCH_API_KEY")):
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
        if _api_key("BRAVE_SEARCH_API_KEY"):
            results, errors = run_refinement_queries(queries, max_results_per_query)
            return results, ["Discovery used Brave fallback: SERPER_API_KEY is not set.", *errors]
        return [], [
            "Broad discovery skipped: SERPER_API_KEY is not set."
        ]

    results: list[SearchResult] = []
    errors: list[str] = []
    headers = {"X-API-KEY": api_key, "Content-Type": "application/json"}
    for query in queries:
        try:
            response = requests.post(
                SERPER_ENDPOINT,
                headers=headers,
                json={"q": query, "num": max_results_per_query},
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as exc:
            errors.append(f"Broad discovery query failed for {query!r}: {exc}")
            continue
        for position, item in enumerate(payload.get("organic", [])[:max_results_per_query], 1):
            results.append(
                SearchResult(
                    title=item.get("title", ""),
                    url=item.get("link", ""),
                    snippet=item.get("snippet", ""),
                    query=query,
                    provider="serper",
                    position=position,
                )
            )
    return results, errors


def run_refinement_queries(
    queries: list[str], max_results_per_query: int = 5
) -> tuple[list[SearchResult], list[str]]:
    """Run precise same-domain follow-up searches through Brave Search."""
    api_key = _api_key("BRAVE_SEARCH_API_KEY")
    if not api_key:
        return [], [
            "Controlled refinement skipped: BRAVE_SEARCH_API_KEY is not set."
        ]

    results: list[SearchResult] = []
    errors: list[str] = []
    headers = {"X-Subscription-Token": api_key, "Accept": "application/json"}
    for index, query in enumerate(queries):
        if index:
            time.sleep(BRAVE_REQUEST_INTERVAL_SECONDS)
        try:
            response = requests.get(
                BRAVE_ENDPOINT,
                headers=headers,
                params={
                    "q": query,
                    "count": max_results_per_query,
                    "extra_snippets": "true",
                    "safesearch": "strict",
                },
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as exc:
            errors.append(f"Refinement query failed for {query!r}: {exc}")
            continue
        for position, item in enumerate(payload.get("web", {}).get("results", [])[:max_results_per_query], 1):
            results.append(
                SearchResult(
                    title=item.get("title", ""),
                    url=item.get("url", ""),
                    snippet=item.get("description", ""),
                    query=query,
                    provider="brave",
                    position=position,
                )
            )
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
