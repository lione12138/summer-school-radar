"""Recognize a dated SLMath call without treating its storage provider as a source."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .application_access import access_flags
from .collector_north_america import SLMATH_API, SLMATH_CONTENT, SLMATH_URL, _FLYER_HOSTS, nomination_window
from .models import Candidate
from .urls import safe_external_url


# Before the link chain was stored, the Dec 2026 snapshot used this one
# menu-linked PDF. Its second page was checked against all eleven dated rows.
_LEGACY_NOTICE = (
    "https://slmath-production-assets.sfo3.digitaloceanspaces.com/ckeditor_assets/attachments/"
    "3315/SLMath_Flyer_-_Summer_Graduate_Schools_2027_-_Nov_30_Update.pdf#page=1"
)
_LISTING = re.compile(re.escape(SLMATH_API) + r"#/(?:current|upcoming)/results/[0-9]+")
_ATTACHMENT = re.compile(
    r"/ckeditor_assets/attachments/[0-9]+/[-a-z0-9_]*summer[_-]graduate[_-]schools[_-](20[0-9]{2})[-a-z0-9_]*\.pdf",
    re.I | re.ASCII,
)


def _linked_notice(candidate: Candidate, url: str, listing: str) -> bool:
    sources = candidate.evidence_sources
    chain = {"nomination_menu": SLMATH_CONTENT, "nomination_notice": url, "nomination_listing": listing}
    if chain.keys() & sources.keys() or "nomination_listing" in candidate.evidence_excerpts:
        return (candidate.evidence_excerpts.get("nomination_listing") == candidate.title
                and all(sources.get(key) == value for key, value in chain.items()))
    # Never use this exception for a partial chain or a different attachment.
    return url == _LEGACY_NOTICE and sources.get("funding_scope") == SLMATH_CONTENT


def verified_nomination_source(candidate: Candidate, url: str) -> bool:
    """Permit the independently hosted notice for this cohort's eligibility only."""
    if (candidate.registry_id != "slmath" or candidate.source_layer != "1"
            or candidate.source_url != SLMATH_URL or candidate.application_link != SLMATH_URL
            or candidate.organizer != "SLMath" or candidate.type != "summer school"
            or candidate.mode != "in-person" or not url or safe_external_url(url) != url):
        return False
    parts = urlsplit(url)
    attachment = _ATTACHMENT.fullmatch(parts.path)
    if (not attachment or parts.netloc not in _FLYER_HOSTS or parts.netloc == urlsplit(SLMATH_URL).netloc
            or url != f"https://{parts.netloc}{parts.path}#page=1"):
        return False
    sources = candidate.evidence_sources
    listing = sources.get("title", "")
    if not isinstance(listing, str) or not _LISTING.fullmatch(listing) or not _linked_notice(candidate, url, listing):
        return False
    if any(sources.get(key) != listing for key in ("start_date", "end_date", "duration_evidence")):
        return False
    if any(sources.get(key) != url for key in (
        "eligibility", "deadline", "deadline_status", "deadline_evidence", "application_opens",
        "opening_evidence", "mode", "mode_evidence",
    )):
        return False
    first, last = candidate.start_date, candidate.end_date
    opens, deadline = candidate.application_opens, candidate.deadline
    if not (first and last and opens and deadline and opens <= deadline <= first <= last
            and first.year == last.year == deadline.year == int(attachment[1])
            and candidate.duration_evidence == f"{first} – {last}"):
        return False
    # Joint catalogue schools use their programme key plus both dates.
    if not (re.fullmatch(r"slmath:school:[0-9]+", candidate.identity_key)
            or candidate.programme_key and candidate.identity_key == f"{candidate.programme_key}:{first}:{last}"):
        return False
    window = candidate.deadline_evidence
    return (candidate.opening_evidence == window
            and nomination_window(candidate.eligibility) == (opens, deadline, window)
            and access_flags(candidate.eligibility) == ["nomination"]
            and re.fullmatch(r"Graduate students from .{1,300}? are eligible to be nominated\. "
                             + re.escape(window), candidate.eligibility, re.I) is not None)
