"""Bounded discovery pages and evidence checks, without a dynamic registry."""
import ipaddress
import socket
from datetime import date
from urllib.parse import urljoin, urlsplit

import requests

from .collect import _HEADERS
from .discovery_content import prepare_discovery_page
from .discovery_filter import _AGGREGATOR_HOSTS, _BLOCKED_HOSTS, _host_matches, discovery_url_key, is_search_redirect
from .http_cache import declared_html_encoding
from .models import Candidate, Page
from .page_validation import require_content_page
from .utils import clean_space
from .urls import safe_external_url


def public_fetch_url(url):
    if not safe_external_url(url):
        raise ValueError("Unsafe discovery URL")
    parts = urlsplit(url)
    hostname = (parts.hostname or "").lower().rstrip(".")
    if is_search_redirect(url) or _host_matches(hostname, _AGGREGATOR_HOSTS | _BLOCKED_HOSTS):
        raise ValueError("Discovery destination is a lead-only domain")
    if parts.username or parts.password or parts.port not in (None, 80, 443):
        raise ValueError("Discovery URL credentials or port rejected")
    addresses = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError("Discovery URL must resolve to public addresses")
    return url


def fetch_discovery_page(source, *, exact_path=False):
    url = source.url
    for _ in range(6):
        # A sibling evidence page may canonicalize a trailing slash. It may
        # not redirect us to a login, a new edition, or a different host.
        if exact_path and url.rstrip("/") != source.url.rstrip("/"):
            raise ValueError("Linked evidence redirected outside its edition path")
        public_fetch_url(url)
        with requests.get(url, headers=_HEADERS, timeout=20, allow_redirects=False, stream=True) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers["Location"])
                continue
            response.raise_for_status()
            if "html" not in response.headers.get("Content-Type", "").lower():
                raise ValueError("Discovery input must be HTML")
            chunks, size = [], 0
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > 2_000_000:
                    raise ValueError("Discovery page exceeds size limit")
                chunks.append(chunk)
            content = b"".join(chunks)
            html = content.decode(declared_html_encoding(response, content) or "utf-8", errors="replace")
        require_content_page(html)
        return prepare_discovery_page(Page(url, "", "", html, source, date.today()))
    raise ValueError("Too many discovery redirects")


def _html_variants(url: str) -> tuple[str, ...]:
    """A bare document and its .htm or .html form, without normalizing routing data."""
    if "?" in url or "#" in url:
        return ()
    name = urlsplit(url).path.rsplit("/", 1)[-1]
    if not name:
        return (url,)
    if name.endswith((".htm", ".html")) and name.count(".") == 1:
        return (url, url.rsplit(".", 1)[0])
    return (url,) if "." in name else (url, url + ".html", url + ".htm")


def discovery_inputs(fetched: list[Page], registered: list[Page], records: list[Candidate]) -> tuple[list[Page], set[str]]:
    """Extract once per destination. Keep the original requests for private attribution."""
    by_source = {}
    for row in records:
        if row.source_layer != "discovery":
            by_source.setdefault(row.source_url, []).append(row)
    fixed = {}
    for page in registered:
        rows = by_source.get(page.url, [])
        if (len(rows) != 1 or page.stale_if_error or page.source.layer == "discovery"
                or page.source.collector or page.catalogue_links or not page.html.strip()
                or rows[0].registry_id != page.source.source_id or not _html_variants(page.source.url)):
            continue
        fixed[page.url] = (rows[0].title, page.html)

    destinations = {}
    for page in fetched:
        destinations.setdefault(page.url, []).append(page)
    inputs, known = [], set()
    for url, group in destinations.items():
        matches = [fixed[key] for key in _html_variants(url) if key in fixed]
        if len(matches) == 1 and all(
            p.title and not p.stale_if_error and not p.catalogue_links and _html_variants(p.source.url)
            and (p.title, p.html) == matches[0] for p in group
        ):
            known.update(discovery_url_key(p.source.url) for p in group)
            continue
        # Prefer a direct fetch for same-path sibling checks, preserving the
        # first destination's position in the query budget.
        inputs.append(next((p for p in group if p.source.url == url), group[0]))
    return inputs, known


def verified_discovery_claims(payload, evidence, candidate):
    """Require affirmative claims tied to literal fetched-page excerpts."""
    from .evidence import document_key, is_discovery_track, linked_date_sources, required_page_quotes, supplement_sources

    claims = payload.get("discovery_verification")
    if payload.get("verdict") != "pass" or not isinstance(claims, dict):
        return False
    by_id = {item["id"]: item for item in evidence if item["kind"] == "official_page"}
    linked = linked_date_sources(candidate)
    supplements = supplement_sources(candidate)
    application = document_key(candidate.application_link)
    primary = document_key(candidate.source_url)
    if linked and "deadline" not in supplements and application != document_key(linked["deadline"]):
        return False
    if not is_discovery_track(candidate):
        excerpts = candidate.evidence_excerpts
        if "organizer" in excerpts and (
            excerpts["organizer"] != candidate.organizer
            or document_key(candidate.evidence_sources.get("organizer", "")) != primary
        ):
            return False
        if "application_institution" in excerpts or "coordinator" in excerpts:
            institution = excerpts.get("application_institution")
            if (not institution or institution not in excerpts.get("application_notice", "")
                    or document_key(candidate.evidence_sources.get("application_institution", "")) != primary
                    or document_key(candidate.evidence_sources.get("application_overview", "")) != application
                    or excerpts.get("location") != candidate.location
                    or document_key(candidate.evidence_sources.get("location", "")) != primary
                    or "mode" in excerpts and excerpts["mode"] != candidate.mode_evidence):
                return False
            if ("coordinator" in excerpts
                    and document_key(candidate.evidence_sources.get("coordinator", "")) != application):
                return False
    # Legacy schedules may be on the overview, but unmarked charges, terms
    # and deadlines never belong to a separate FAQ, Funding or Dates page.
    for field in ("deadline", "fee", "funding", "eligibility"):
        origin = candidate.evidence_sources.get(field)
        if field not in supplements and origin and document_key(origin) not in {primary, application}:
            return False
    # Recheck the final, budget-limited packet. Field extracts, AI suggestions
    # or a duplicate quote on another page cannot stand in for official text.
    documents = {document_key(item["source_url"]) for item in by_id.values()} - {""}
    if supplements and not {primary, application} <= documents:
        return False
    for url, raw in required_page_quotes(candidate):
        doc, excerpt = document_key(url), clean_space(raw)
        if not doc or not excerpt or not any(
            document_key(item["source_url"]) == doc and excerpt in clean_space(item["text"])
            for item in by_id.values()
        ):
            return False
    for field in ("official_source", "research_training", "application_link"):
        claim = claims.get(field, {})
        if not isinstance(claim, dict) or claim.get("verified") is not True:
            return False
        ids, quote = claim.get("evidence_ids"), clean_space(str(claim.get("quote", "")))
        if not isinstance(ids, list) or not ids or len(quote) < 20:
            return False
        if any(not isinstance(key, str) or key not in by_id for key in ids):
            return False
        sources = [by_id[key] for key in ids]
        if field == "application_link":
            sources = [item for item in sources if document_key(item["source_url"]) == application]
            if "application_notice" in candidate.evidence_excerpts:
                route = candidate.evidence_excerpts.get("application_link", "")
                if (not route or route not in quote or not {"duration", "deadline"} <= supplements.keys()
                        or application == primary
                        or document_key(candidate.evidence_sources.get(field, "")) != application):
                    return False
            if is_discovery_track(candidate):
                link = candidate.evidence_excerpts.get("application_link", "")
                section = candidate.evidence_excerpts.get("application_instructions", "")
                name = candidate.title.rsplit(" – ", 1)[-1]
                # A literal citation can include the prerequisite sentence
                # before the link, but cannot come from a different section.
                if (not link or not name or name not in quote or quote not in section
                        or not (link in quote or quote in link)):
                    return False
        if not any(quote in clean_space(item["text"]) for item in sources):
            return False
    return application in documents
