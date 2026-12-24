"""Bounded discovery pages and evidence checks, without a dynamic registry."""
import ipaddress
import socket
from datetime import date
from urllib.parse import urljoin, urlsplit

import requests

from .collect import _HEADERS
from .discovery_content import prepare_discovery_page
from .discovery_filter import _AGGREGATOR_HOSTS, _BLOCKED_HOSTS, _host_matches, is_search_redirect
from .models import Page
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
            html = b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
        require_content_page(html)
        return prepare_discovery_page(Page(url, "", "", html, source, date.today()))
    raise ValueError("Too many discovery redirects")


def verified_discovery_claims(payload, evidence, candidate):
    """Require affirmative claims tied to literal fetched-page excerpts."""
    from .evidence import document_key, linked_date_sources

    claims = payload.get("discovery_verification")
    if payload.get("verdict") != "pass" or not isinstance(claims, dict):
        return False
    by_id = {item["id"]: item for item in evidence if item["kind"] == "official_page"}
    linked = linked_date_sources(candidate)
    if linked:
        schedule = document_key(linked["duration"])
        deadline = document_key(linked["deadline"])
        # Recheck the final, budget-limited packet. Field extracts or AI
        # suggestions cannot stand in for a missing official-page excerpt.
        if document_key(candidate.application_link) != deadline:
            return False
        for doc, raw in ((deadline, candidate.deadline_evidence), (schedule, candidate.duration_evidence)):
            excerpt = clean_space(raw)
            if not excerpt or not any(document_key(item["source_url"]) == doc and excerpt in clean_space(item["text"])
                                      for item in by_id.values()):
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
        if linked and field == "application_link":
            sources = [item for item in sources if document_key(item["source_url"]) == deadline]
        if not any(quote in clean_space(item["text"]) for item in sources):
            return False
    if linked:
        return True
    fetched = {item["source_url"].rstrip("/") for item in by_id.values()}
    return candidate.application_link.rstrip("/") in fetched
