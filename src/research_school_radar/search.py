from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import requests


BRAVE_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
SERPER_ENDPOINT = "https://google.serper.dev/search"
RESOLUTION_BUDGET = 8
# The Brave Search free plan allows roughly one request per second.
BRAVE_REQUEST_INTERVAL_SECONDS = 1.1


@dataclass(slots=True)
class SearchResult:
    title: str
    url: str
    snippet: str
    query: str
    provider: str = ""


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
        for item in payload.get("organic", []):
            results.append(
                SearchResult(
                    title=item.get("title", ""),
                    url=item.get("link", ""),
                    snippet=item.get("snippet", ""),
                    query=query,
                    provider="serper",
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
        for item in payload.get("web", {}).get("results", []):
            results.append(
                SearchResult(
                    title=item.get("title", ""),
                    url=item.get("url", ""),
                    snippet=item.get("description", ""),
                    query=query,
                    provider="brave",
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
