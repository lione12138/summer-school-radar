from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from datetime import date
from time import sleep
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from .http_cache import HttpCache, get_with_cache
from .models import Page, Source
from .utils import clean_space
from .page_validation import require_content_page


DEFAULT_TIMEOUT = 30
DEFAULT_MAX_WORKERS = 6
MAX_SOURCE_RECHECKS = 24
RECHECK_WORKERS = 3

# A realistic browser header set. Many public pages return 403 to a bare bot
# User-Agent even though the content is open; a normal browser UA fixes that.
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
}


def _meta_refresh_target(html: str, base_url: str) -> str | None:
    """The destination of a <meta http-equiv="refresh"> redirect, if any.

    Annual schools (e.g. LxMLS) serve a tiny landing page that meta-refreshes to
    the current edition; requests does not follow that, so we resolve it here."""
    soup = BeautifulSoup(html, "html.parser")
    meta = soup.find("meta", attrs={"http-equiv": re.compile("refresh", re.IGNORECASE)})
    if not meta:
        return None
    match = re.search(r"url=([^;\s]+)", str(meta.get("content", "")), flags=re.IGNORECASE)
    if not match:
        return None
    return urljoin(base_url, match.group(1).strip().strip("'\""))


def fetch_source(
    source: Source,
    user_agent: str = "summer-school-radar/0.1",
    *,
    http_cache: HttpCache | None = None,
) -> Page:
    if getattr(source, "render", False):
        from .render import fetch_rendered, render_available

        if render_available():
            return fetch_rendered(source, user_agent)
        # Playwright is not installed: fall back to a plain request. JS-rendered
        # pages will yield little, but the scan still runs.
    headers = dict(_HEADERS)
    if source.programme_key == "oist-ocnc":
        # OIST serves the course announcement to the scanner's own HTTP
        # identity. A browser-like request can receive a JS challenge instead.
        headers = {"User-Agent": user_agent}
    request_get = requests.get
    if source.tls_trust == "system":
        from .tls_transport import get_with_system_trust
        request_get = get_with_system_trust
    elif source.tls_trust != "default":
        raise ValueError(f"Unsupported TLS trust setting: {source.tls_trust}")
    response = get_with_cache(
        source.url,
        headers=headers,
        timeout=DEFAULT_TIMEOUT,
        cache=http_cache,
        request_get=request_get,
        validate_text=require_content_page,
    )
    stale_if_error = response.stale_if_error
    html = response.text
    refresh_url = _meta_refresh_target(html, response.url)
    if refresh_url and refresh_url != response.url:
        response = get_with_cache(
            refresh_url,
            headers=headers,
            timeout=DEFAULT_TIMEOUT,
            cache=http_cache,
            request_get=request_get,
            validate_text=require_content_page,
        )
        stale_if_error = stale_if_error or response.stale_if_error
        html = response.text
    soup = BeautifulSoup(html, "html.parser")
    for element in soup(["script", "style", "noscript"]):
        element.decompose()
    title = clean_space(soup.title.get_text(" ")) if soup.title else source.name
    text = clean_space(soup.get_text(" "))
    return Page(
        url=response.url,
        title=title or source.name,
        text=text,
        html=html,
        source=source,
        fetched_at=date.today(),
        stale_if_error=stale_if_error,
    )


def collect_sources(
    sources: list[Source],
    max_workers: int = DEFAULT_MAX_WORKERS,
    *,
    http_cache: HttpCache | None = None,
) -> tuple[list[Page], list[str]]:
    """Give interrupted registry requests one quieter pass after the initial pool drains."""
    mark = len(http_cache.warning_records) if http_cache else 0
    pages, errors = _collect_once(sources, max_workers, http_cache=http_cache)
    if not http_cache:
        return pages, errors

    # Only a recent fallback from this batch can qualify. Never schedule an
    # HTTP rejection, rate limit, failed certificate or unverified discovery URL.
    failures = http_cache.warning_records[mark:]
    eligible = {record.get("url") for record in failures if record.get("retryable")}
    eligible.difference_update(record.get("url") for record in failures if not record.get("retryable"))
    retry = {}
    hosts = set()
    for index, page in enumerate(pages):
        source = page.source
        if (not page.stale_if_error or source.url not in eligible or source.render
                or source.collector or source.layer == "discovery"):
            continue
        host = urlsplit(source.url).hostname
        if not host or host in hosts:
            continue
        retry[index] = source
        hosts.add(host)
        if len(retry) >= MAX_SOURCE_RECHECKS:
            break
    if not retry:
        return pages, errors

    sleep(1)
    checked, issues = _collect_once(list(retry.values()), min(max_workers, RECHECK_WORKERS), http_cache=http_cache)
    http_cache._increment_stat("source_rechecks", len(retry))
    http_cache._increment_stat("sources_recovered", sum(not p.stale_if_error for p in checked))
    by_url = {page.source.url: page for page in checked}
    # A second transport failure still yields a stale page. A definitive
    # refusal or challenge on recheck must supersede the earlier fallback.
    result = [by_url.get(page.source.url) if i in retry else page for i, page in enumerate(pages)]
    return [page for page in result if page is not None], [*errors, *issues]


def _collect_once(
    sources: list[Source],
    max_workers: int,
    *,
    http_cache: HttpCache | None,
) -> tuple[list[Page], list[str]]:
    if not sources:
        return [], []
    workers = max(1, min(max_workers, len(sources)))
    if workers == 1:
        return _collect_sources_serial(sources, http_cache=http_cache)

    pages_by_index: dict[int, Page] = {}
    errors_by_index: dict[int, str] = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        future_to_source = {
            executor.submit(copy_context().run, _fetch_with_optional_cache, source, http_cache): (index, source)
            for index, source in enumerate(sources)
        }
        for future in as_completed(future_to_source):
            index, source = future_to_source[future]
            try:
                pages_by_index[index] = future.result()
            except Exception as exc:  # noqa: BLE001 - one failing source must never abort the scan.
                errors_by_index[index] = f"{source.name}: {exc}"

    pages = [pages_by_index[index] for index in sorted(pages_by_index)]
    errors = [errors_by_index[index] for index in sorted(errors_by_index)]
    return pages, errors


def _collect_sources_serial(
    sources: list[Source],
    *,
    http_cache: HttpCache | None = None,
) -> tuple[list[Page], list[str]]:
    pages: list[Page] = []
    errors: list[str] = []
    for source in sources:
        try:
            pages.append(_fetch_with_optional_cache(source, http_cache))
        except Exception as exc:  # noqa: BLE001 - one failing source must never abort the scan.
            errors.append(f"{source.name}: {exc}")
    return pages, errors


def _fetch_with_optional_cache(source: Source, http_cache: HttpCache | None) -> Page:
    if http_cache is None:
        return fetch_source(source)
    return fetch_source(source, http_cache=http_cache)
