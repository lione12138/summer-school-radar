from __future__ import annotations

import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from dataclasses import dataclass, field
from itertools import zip_longest
from typing import Callable, Iterator, Sequence
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from .collect import DEFAULT_MAX_WORKERS, fetch_source
from .discovery_filter import discovery_url_key
from .evidence import document_key
from .evidence_signals import strong_signals
from .models import Page, Source
from .search import SearchResult, run_refinement_queries
from .semantic import SemanticChunk
from .utils import clean_space


CRITICAL_FIELDS = (
    "application_deadline",
    "fee",
    "funding",
    "application_url",
    "start_date",
    "end_date",
    "location",
)

_LINK_TERMS = {
    "application": 9,
    "apply": 8,
    "registration": 9,
    "register": 8,
    "deadline": 9,
    "important dates": 8,
    "key dates": 8,
    "fees": 9,
    "fee": 8,
    "tuition": 8,
    "rates": 8,
    "cost": 7,
    "funding": 8,
    "scholarship": 8,
    "grant": 7,
    "financial support": 8,
    "practical information": 6,
    "admission": 6,
    "find out more": 2,
}
_FIELD_TERMS = {
    "application_deadline": ("application", "apply", "registration", "register", "deadline", "dates"),
    "application_url": ("application", "apply", "registration", "register", "admission"),
    "fee": ("fee", "fees", "tuition", "rates", "cost"),
    "funding": ("funding", "scholarship", "grant", "financial support", "bursary", "waiver"),
    "start_date": ("dates", "schedule", "programme", "program", "practical information"),
    "end_date": ("dates", "schedule", "programme", "program", "practical information"),
    "location": ("location", "venue", "practical information", "accommodation"),
}
_NON_HTML_SUFFIXES = (
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".ppt",
    ".pptx",
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".zip",
)
_BLOCKED_HOSTS = {
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "twitter.com",
    "x.com",
    "youtube.com",
}


@dataclass(slots=True)
class FollowUpConfig:
    enabled: bool = True
    max_rounds: int = 2
    max_opportunities: int = 20
    max_queries_per_opportunity: int = 2
    max_results_per_query: int = 3
    max_pages_per_opportunity: int = 4
    max_total_followup_pages: int = 60
    max_followup_chunks_per_opportunity: int = 8
    max_total_chars_per_followup_request: int = 12000
    official_domains_only: bool = True
    external_search_enabled: bool = True
    max_total_search_queries: int = 8


@dataclass(slots=True)
class FollowUpCollection:
    pages_by_parent: dict[str, list[Page]] = field(default_factory=dict)
    missing_fields_by_parent: dict[str, list[str]] = field(default_factory=dict)
    search_queries: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    fetched_page_count: int = 0
    page_attempts: int = 0
    missing_parent_pages: int = 0
    search_queries_considered: int = 0
    search_skipped_capacity: int = 0
    search_skipped_budget: int = 0
    search_skipped_ambiguous: int = 0

    @property
    def pages(self) -> list[Page]:
        unique: dict[str, Page] = {}
        for pages in self.pages_by_parent.values():
            for page in pages:
                unique.setdefault(_normalize_url(page.url), page)
        return list(unique.values())


def missing_critical_fields(item: dict) -> list[str]:
    extraction = item.get("llm_extraction", {})
    if not isinstance(extraction, dict):
        return list(CRITICAL_FIELDS)
    return [field for field in CRITICAL_FIELDS if not _known_field(extraction.get(field))]


def needs_follow_up(item: dict) -> bool:
    warnings = {str(warning) for warning in item.get("validation_warnings", [])}
    if warnings.intersection({"index_or_listing_page", "deadline_past", "event_past"}):
        return False
    if "llm_json_parse_failed" in warnings or "no_evidence_snippets" in warnings:
        return False
    if any(warning.startswith("llm_unavailable:") for warning in warnings):
        return False
    extraction = item.get("llm_extraction", {})
    if not isinstance(extraction, dict):
        return False
    title = _field_text(extraction.get("title")) or clean_space(str(item.get("page_title", "")))
    if not title or title.lower() == "unknown":
        return False
    status = _field_text(extraction.get("registration_status")).lower()
    if status == "closed":
        return False
    return bool(missing_critical_fields(item))


def follow_up_links(
    page: Page,
    missing_fields: Sequence[str],
    *,
    limit: int,
    official_domains_only: bool = True,
    unavailable=(),
) -> list[str]:
    if limit <= 0 or not page.html:
        return []
    soup = BeautifulSoup(page.html, "html.parser")
    scored: dict[str, int] = {}
    wanted_terms = {
        term
        for field in missing_fields
        for term in _FIELD_TERMS.get(field, ())
    }
    for anchor in soup.find_all("a", href=True):
        label = clean_space(anchor.get_text(" "))
        href = _normalize_url(urljoin(page.url, str(anchor.get("href", ""))))
        if (not href or href == _normalize_url(page.url) or not _fetchable_url(href)
                or discovery_url_key(href) in unavailable):
            continue
        if official_domains_only and not _same_official_domain(page.url, href):
            continue
        haystack = f"{label} {href}".lower()
        score = sum(weight for term, weight in _LINK_TERMS.items() if term in haystack)
        score += sum(4 for term in wanted_terms if term in haystack)
        if score:
            scored[href] = max(score, scored.get(href, 0))
    return [url for url, _score in sorted(scored.items(), key=lambda item: (-item[1], item[0]))[:limit]]


def _search_plan(
    selected: Sequence[dict], result: FollowUpCollection, config: FollowUpConfig,
) -> dict[str, str]:
    """Allocate one query per parent before spending any second slots."""
    owners: dict[str, set[str]] = defaultdict(set)
    for item in selected:
        parent = item["page_url"]
        fields = _fields_not_covered(result.missing_fields_by_parent[parent], result.pages_by_parent[parent])
        for query in _search_queries(item, fields, config.max_queries_per_opportunity):
            owners[query].add(parent)
    result.search_queries_considered = len(owners)
    per_parent: dict[str, list[str]] = defaultdict(list)
    for query, parents in owners.items():
        # The same title and host can refer to different editions. Search
        # returns only the query, so no record can safely claim that result.
        if len(parents) != 1:
            result.search_skipped_ambiguous += 1
            continue
        parent = next(iter(parents))
        free = config.max_pages_per_opportunity - len(result.pages_by_parent[parent])
        if len(per_parent[parent]) >= free or config.max_results_per_query <= 0:
            result.search_skipped_capacity += 1
            continue
        per_parent[parent].append(query)
    remaining = config.max_total_followup_pages - result.page_attempts
    plan = {}
    for group in zip_longest(*per_parent.values()):
        for parent, query in zip(per_parent, group):
            if not query:
                continue
            if len(plan) >= remaining:
                result.search_skipped_capacity += 1
            elif len(plan) >= config.max_total_search_queries:
                result.search_skipped_budget += 1
            else:
                plan[query] = parent
    return plan


def _search_targets(
    hits: Sequence[SearchResult], plan: dict[str, str], config: FollowUpConfig, blocked: set[str],
) -> Iterator[tuple[str, str]]:
    """Keep a result only when it has one parent. Interleave by query, then rank."""
    by_query: dict[str, list[str]] = {query: [] for query in plan}
    owners: dict[str, set[str]] = defaultdict(set)
    for hit in hits:
        parent = plan.get(hit.query)
        url = _normalize_url(hit.url)
        if (not parent or not url or not _fetchable_url(url) or discovery_url_key(url) in blocked
                or config.official_domains_only and not _same_official_domain(parent, url)):
            continue
        owners[discovery_url_key(url)].add(parent)
        by_query[hit.query].append(url)
    for group in zip_longest(*by_query.values()):
        for query, url in zip(plan, group):
            if not url:
                continue
            key = discovery_url_key(url)
            if key not in blocked and len(owners[key]) == 1:
                blocked.add(key)
                yield plan[query], url


def collect_follow_up_pages(
    items: Sequence[dict],
    pages: Sequence[Page],
    config: FollowUpConfig,
    *,
    max_workers: int = DEFAULT_MAX_WORKERS,
    fetcher: Callable[[Source], Page] = fetch_source,
    searcher: Callable[[list[str], int], tuple[list[SearchResult], list[str]]] = run_refinement_queries,
    unavailable=(),
) -> FollowUpCollection:
    if not config.enabled or config.max_total_followup_pages <= 0:
        return FollowUpCollection()

    page_by_url = {_normalize_url(page.url): page for page in pages}
    selected = []
    missing_parents = 0
    for item in items:
        if len(selected) >= config.max_opportunities:
            break
        if not needs_follow_up(item):
            continue
        parent = _normalize_url(str(item.get("page_url", "")))
        if not parent or parent not in page_by_url or page_by_url[parent].stale_if_error:
            missing_parents += 1
            continue
        selected.append(item)
    result = FollowUpCollection(
        missing_parent_pages=missing_parents,
        pages_by_parent={str(item.get("page_url", "")): [] for item in selected},
        missing_fields_by_parent={
            str(item.get("page_url", "")): missing_critical_fields(item) for item in selected
        },
    )
    if not selected:
        return result

    parents = {url: page_by_url[_normalize_url(url)] for url in result.pages_by_parent}
    frontier = {url: [page] for url, page in parents.items()}

    fetched_by_url: dict[str, Page] = {}
    seen_by_parent = {parent: {_normalize_url(parent)} for parent in parents}
    tasks: dict[str, set[str]] = defaultdict(set)
    sources: dict[str, Source] = {}
    capacity = dict.fromkeys(parents, config.max_pages_per_opportunity)

    def reserve(parent: str, page: Page, url: str, *, note: str = "AI follow-up link") -> None:
        # Reserve before fetching. A concurrent batch cannot exceed either cap.
        if url in seen_by_parent[parent] or capacity[parent] <= 0:
            return
        if url not in tasks and result.page_attempts + len(tasks) >= config.max_total_followup_pages:
            return
        seen_by_parent[parent].add(url)
        tasks[url].add(parent)
        sources.setdefault(url, _linked_source(page, url, note=note))
        capacity[parent] -= 1

    def fetch_pending(*, search: bool = False) -> dict[str, list[Page]]:
        # Failed requests consume the global request budget but leave room
        # for another page on the same record.
        result.page_attempts += len(tasks)
        fetched, warnings = _fetch_tasks(tasks, sources, fetcher=fetcher, max_workers=max_workers)
        result.warnings.extend(warnings)
        fetched_by_url.update(fetched)
        next_frontier: dict[str, list[Page]] = defaultdict(list)
        for url in tasks:
            page = fetched.get(url)
            # A search engine redirect to another call cannot establish ownership.
            if not page or search and discovery_url_key(page.url) != discovery_url_key(url):
                continue
            for parent in sorted(tasks[url]):
                result.pages_by_parent[parent].append(page)
                next_frontier[parent].append(page)
        tasks.clear()
        sources.clear()
        for parent, pages in result.pages_by_parent.items():
            capacity[parent] = config.max_pages_per_opportunity - len(pages)
        return dict(next_frontier)

    for _round in range(max(0, config.max_rounds)):
        # A model may already have identified the official application portal
        # while deadline/fee/status remain missing. Fetch that exact URL even
        # when its anchor label is the unhelpful "Find out more".
        if _round == 0:
            for item in selected:
                parent = str(item.get("page_url", ""))
                extraction = item.get("llm_extraction", {})
                application_url = (
                    _normalize_url(_field_text(extraction.get("application_url")))
                    if isinstance(extraction, dict)
                    else ""
                )
                if (
                    application_url
                    and application_url != _normalize_url(parent)
                    and _fetchable_url(application_url)
                    and discovery_url_key(application_url) not in unavailable
                    and (
                        not config.official_domains_only
                        or _same_official_domain(parent, application_url)
                    )
                ):
                    reserve(parent, parents[parent], application_url)
        for parent, frontier_pages in frontier.items():
            if capacity[parent] <= 0:
                continue
            for source_page in frontier_pages:
                links = follow_up_links(
                    source_page,
                    result.missing_fields_by_parent[parent],
                    limit=config.max_pages_per_opportunity,
                    official_domains_only=config.official_domains_only,
                    unavailable=unavailable,
                )
                for url in links:
                    reserve(parent, source_page, url)
                    if capacity[parent] <= 0:
                        break
        if not tasks:
            break
        frontier = fetch_pending()
        if result.page_attempts >= config.max_total_followup_pages:
            break

    if config.external_search_enabled:
        query_to_parent = _search_plan(selected, result, config)
        if query_to_parent:
            queries = list(query_to_parent)
            result.search_queries.extend(queries)
            try:
                search_results, search_warnings = searcher(queries, config.max_results_per_query)
            except Exception as exc:  # noqa: BLE001 - optional search must not abort follow-up retrieval.
                search_results = []
                search_warnings = [f"follow_up_search_failed:{exc}"]
            result.warnings.extend(search_warnings)
            blocked = {discovery_url_key(url) for seen in seen_by_parent.values() for url in seen}
            blocked.update(discovery_url_key(_normalize_url(str(item.get("page_url", "")))) for item in items)
            blocked.update(unavailable)
            blocked.update(discovery_url_key(page.url) for page in fetched_by_url.values())
            for parent, url in _search_targets(search_results, query_to_parent, config, blocked):
                reserve(parent, parents[parent], url, note="Controlled search result")
            if tasks:
                fetch_pending(search=True)

    result.pages_by_parent = {
        parent: _unique_pages(parent_pages) for parent, parent_pages in result.pages_by_parent.items() if parent_pages
    }
    result.fetched_page_count = len(fetched_by_url)
    result.warnings = _dedupe(result.warnings)
    return result


def _cover_missing_fields(
    chunks: Sequence[SemanticChunk], fields: Sequence[str], limit: int,
) -> list[SemanticChunk]:
    """Prefer new answers before another highly ranked passage on the same subject."""
    kinds = {"application_deadline": "deadline", "application_url": "application",
             "start_date": "date", "end_date": "date"}
    missing = {kinds.get(field, field) for field in fields}
    options = [(chunk, strong_signals(chunk.text)) for chunk in chunks]
    selected = []
    used = set()
    while options and len(selected) < limit:
        best = max(range(len(options)), key=lambda i: (
            len(missing & options[i][1]), options[i][0].page_url not in used, options[i][0].score,
        ))
        chunk, covered = options.pop(best)
        missing.difference_update(covered)
        used.add(chunk.page_url)
        selected.append(chunk)
    return selected


def build_follow_up_chunks(
    initial_chunks: Sequence[SemanticChunk],
    follow_up_chunks: Sequence[SemanticChunk],
    collection: FollowUpCollection,
    *,
    max_followup_chunks_per_opportunity: int,
) -> list[SemanticChunk]:
    initial_by_url: dict[str, list[SemanticChunk]] = defaultdict(list)
    followup_by_url: dict[str, list[SemanticChunk]] = defaultdict(list)
    for chunk in initial_chunks:
        initial_by_url[document_key(chunk.page_url)].append(chunk)
    for chunk in follow_up_chunks:
        followup_by_url[document_key(chunk.page_url)].append(chunk)

    merged: list[SemanticChunk] = []
    for parent, pages in collection.pages_by_parent.items():
        base_chunks = initial_by_url.get(document_key(parent), [])
        related_chunks = [
            chunk
            for page in pages if not page.stale_if_error
            for chunk in followup_by_url.get(document_key(page.url), [])
        ]
        if not base_chunks or not related_chunks or max_followup_chunks_per_opportunity <= 0:
            continue
        selected = base_chunks + _cover_missing_fields(
            related_chunks, collection.missing_fields_by_parent.get(parent, []), max_followup_chunks_per_opportunity,
        )
        for index, chunk in enumerate(selected):
            merged.append(
                SemanticChunk(
                    page_url=parent,
                    page_title=base_chunks[0].page_title,
                    source_name=base_chunks[0].source_name,
                    chunk_index=index,
                    text=f"[Official source page: {chunk.page_url}] {chunk.text}",
                    score=chunk.score,
                )
            )
    return merged


def merge_follow_up_items(initial_items: Sequence[dict], revised_items: Sequence[dict], collection: FollowUpCollection) -> list[dict]:
    revised_by_url = {str(item.get("page_url", "")): item for item in revised_items}
    merged: list[dict] = []
    for original in initial_items:
        page_url = str(original.get("page_url", ""))
        revised = revised_by_url.get(page_url)
        chosen = (
            revised
            if revised is not None and not _fatal_item(revised) and _item_quality(revised) >= _item_quality(original)
            else original
        )
        item = dict(chosen)
        related_pages = collection.pages_by_parent.get(page_url, [])
        if related_pages:
            item["follow_up"] = {
                "missing_fields_before": collection.missing_fields_by_parent.get(page_url, []),
                "related_page_urls": [page.url for page in related_pages],
                "re_extracted": chosen is revised,
            }
        merged.append(item)
    return merged


def _fetch_tasks(
    tasks: dict[str, set[str]],
    sources: dict[str, Source],
    *,
    fetcher: Callable[[Source], Page],
    max_workers: int,
) -> tuple[dict[str, Page], list[str]]:
    fetched: dict[str, Page] = {}
    warnings: list[str] = []
    valid = [(url, sources[url]) for url in tasks if url in sources]
    workers = max(1, min(max_workers, len(valid))) if valid else 1
    if workers == 1:
        for url, source in valid:
            try:
                fetched[url] = fetcher(source)
            except Exception as exc:  # noqa: BLE001 - optional follow-up must not abort a scan.
                warnings.append(f"follow_up_fetch_failed:{url}:{exc}")
        return fetched, warnings
    with ThreadPoolExecutor(max_workers=workers) as executor:
        future_to_url = {executor.submit(copy_context().run, fetcher, source): url for url, source in valid}
        for future in as_completed(future_to_url):
            url = future_to_url[future]
            try:
                fetched[url] = future.result()
            except Exception as exc:  # noqa: BLE001 - optional follow-up must not abort a scan.
                warnings.append(f"follow_up_fetch_failed:{url}:{exc}")
    return fetched, warnings


def _linked_source(page: Page, url: str, *, note: str = "AI follow-up link") -> Source:
    source = page.source
    return Source(
        name=source.name,
        url=url,
        layer=source.layer,
        region=source.region,
        source_type=source.source_type,
        keywords=list(source.keywords),
        notes=f"{note} from {page.url}",
        enabled=True,
        blocked_link_domains=list(source.blocked_link_domains),
        render=source.render,
    )


def _search_queries(item: dict, missing_fields: Sequence[str], limit: int) -> list[str]:
    if limit <= 0 or not missing_fields:
        return []
    extraction = item.get("llm_extraction", {})
    title = _field_text(extraction.get("title")) if isinstance(extraction, dict) else ""
    title = title if title and title.lower() != "unknown" else clean_space(str(item.get("page_title", "")))
    hostname = urlsplit(str(item.get("page_url", ""))).hostname or ""
    if not title or not hostname:
        return []
    queries: list[str] = []
    application_fields = {"application_deadline", "application_url", "start_date", "end_date", "location"}
    if application_fields.intersection(missing_fields):
        queries.append(f'site:{hostname} "{title}" application registration deadline dates')
    if {"fee", "funding"}.intersection(missing_fields):
        queries.append(f'site:{hostname} "{title}" fee funding scholarship cost')
    return queries[:limit]


def _fields_not_covered(fields: Sequence[str], pages: Sequence[Page]) -> list[str]:
    text = " ".join(page.text for page in pages).lower()
    html = " ".join(page.html for page in pages).lower()
    covered = {
        "application_deadline": bool(re.search(r"\b(application|registration|apply).{0,80}\b(deadline|close|until)\b", text)),
        "application_url": bool(re.search(r"\b(apply|application form|register|registration)\b", text + " " + html)),
        "fee": bool(re.search(r"\b(fee|tuition|cost|rates?)\b|[€$£]\s*\d", text)),
        "funding": bool(re.search(r"\b(scholarship|funding|grant|bursary|waiver|financial support)\b", text)),
        "start_date": bool(re.search(r"\b20\d{2}\b", text)),
        "end_date": bool(re.search(r"\b20\d{2}\b", text)),
        "location": bool(re.search(r"\b(location|venue|campus|takes place|hosted at)\b", text)),
    }
    return [field for field in fields if not covered.get(field, False)]


def _known_field(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    value = entry.get("value")
    if isinstance(value, (list, dict)):
        return bool(value)
    return clean_space(str(value or "")).lower() not in {"", "unknown"}


def _field_text(entry: object) -> str:
    if not isinstance(entry, dict):
        return ""
    value = entry.get("value", "")
    return clean_space(str(value)) if not isinstance(value, (list, dict)) else ""


def _item_quality(item: dict) -> tuple[int, int]:
    extraction = item.get("llm_extraction", {})
    known = sum(_known_field(extraction.get(field)) for field in CRITICAL_FIELDS) if isinstance(extraction, dict) else 0
    fatal = sum(
        str(warning).startswith(("llm_unavailable:", "llm_json_parse_failed", "no_evidence_snippets"))
        for warning in item.get("validation_warnings", [])
    )
    return known, -fatal


def _fatal_item(item: dict) -> bool:
    warnings = [str(warning) for warning in item.get("validation_warnings", [])]
    return any(
        warning == "llm_json_parse_failed"
        or warning == "no_evidence_snippets"
        or warning.startswith("llm_unavailable:")
        for warning in warnings
    )


def _normalize_url(url: str) -> str:
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return ""
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return ""
    path = parts.path or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))


def _fetchable_url(url: str) -> bool:
    parts = urlsplit(url)
    hostname = (parts.hostname or "").lower()
    if any(hostname == blocked or hostname.endswith(f".{blocked}") for blocked in _BLOCKED_HOSTS):
        return False
    return not parts.path.lower().endswith(_NON_HTML_SUFFIXES)


def _same_official_domain(left: str, right: str) -> bool:
    left_host = (urlsplit(left).hostname or "").lower().removeprefix("www.")
    right_host = (urlsplit(right).hostname or "").lower().removeprefix("www.")
    if not left_host or not right_host:
        return False
    return (
        left_host == right_host
        or left_host.endswith(f".{right_host}")
        or right_host.endswith(f".{left_host}")
        or _registrable_domain(left_host) == _registrable_domain(right_host)
    )


def _registrable_domain(host: str) -> str:
    labels = [label for label in host.split(".") if label]
    if len(labels) <= 2:
        return ".".join(labels)
    common_second_level_suffixes = {
        "ac.uk", "co.uk", "org.uk", "gov.uk",
        "com.au", "edu.au", "org.au",
        "co.nz", "ac.nz", "co.jp",
    }
    suffix = ".".join(labels[-2:])
    return ".".join(labels[-3:]) if suffix in common_second_level_suffixes else suffix


def _unique_pages(pages: Sequence[Page]) -> list[Page]:
    unique: dict[str, Page] = {}
    for page in pages:
        unique.setdefault(_normalize_url(page.url), page)
    return list(unique.values())


def _dedupe(values: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))
