"""Read-only, maintainer-checked guidance tied to one complete audited record."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .browse_topics import browse_candidate
from .detail_content import duration_binding, normalize_detail_sections
from .edition_links import _usable
from .models import Candidate


_KINDS = {"documents", "references", "context", "audience"}
_FIELDS = {"check", "heading", "heading_zh", "text", "text_zh", "source_url"}


def _portal(c: Candidate) -> bool:
    # Only compare the exact portal in the reviewed record. A login query
    # or booking identifier must never become a citation or a redirect target.
    if _usable(c.application_link):
        return True
    if c.source_url.startswith("https://www.ictp-saifr.org/"):
        slug = urlsplit(c.source_url).path.strip("/")
        return bool(re.fullmatch(r"[a-z0-9-]+", slug) and
                    c.application_link == f"https://sis.ictp-saifr.org/login?redir=/applications/{slug}")
    return bool(c.source_url.startswith("https://www.embl.org/about/info/course-and-conference-office/events/")
                and c.registry_id == c.source_url and c.evidence_sources.get("application_link") == c.source_url
                and re.fullmatch(r"https://embl\.ungerboeck\.com/PROD/emc00/register\.aspx\?aat=[a-f0-9]{64,128}",
                                 c.application_link))


def _source(c: Candidate, url: str) -> bool:
    if not _usable(url):
        return False
    if urlsplit(url).hostname == urlsplit(c.source_url).hostname:
        return True
    # A separate host must already be attested by the underlying application or fee evidence.
    return url == c.application_link and (
        c.evidence_sources.get("application_link") == url or
        all(c.evidence_sources.get(k) == url for k in ("fee", "deadline", "fee_evidence", "deadline_evidence"))
    )


def _eligible(c: Candidate) -> bool:
    if (c.sessions or c.source_conflicts or not c.deadline or not c.duration_days
            or not c.deadline_evidence.strip() or not c.duration_evidence.strip()
            or not _usable(c.source_url) or not _portal(c)):
        return False
    if c.source_layer == "discovery":
        if not c.discovery_verified or not c.start_date:
            return False
    elif c.source_layer not in {"1", "1.5", "2"} or not c.registry_id:
        return False
    if not c.start_date:
        return (not c.end_date and c.registry_id == c.source_url and c.source_layer == "1"
                and c.duration_days > 0 and str(c.deadline.year) in c.deadline_evidence)
    return bool(c.end_date and c.deadline < c.start_date <= c.end_date
                and (c.end_date - c.start_date).days + 1 == c.duration_days)


def bind_call_notes(c: Candidate, rules: list[dict]) -> None:
    """Reapply only the current local review. Ambiguous matches fail closed."""
    c.reviewed_call = None
    if not rules or not _eligible(c):
        return
    from .record_audit import reviewed_facts

    key = reviewed_facts(c)
    matches = [r for r in rules if r.get("reviewed_facts") == key and r.get("url") == c.source_url
               and r.get("edition_year") == (c.start_date or c.deadline).year]
    if len(matches) != 1:
        return
    notes = matches[0]["application_notes"]
    if not isinstance(notes, list) or not notes:
        return
    if not all(isinstance(n, dict) and set(n) == _FIELDS and isinstance(n["check"], str)
               and n["check"] in _KINDS for n in notes):
        return
    if any(sum(n["check"] == kind for n in notes) > 1 for kind in _KINDS - {"context"}):
        return
    starts = c.start_date.isoformat() if c.start_date else duration_binding(c)
    sections = normalize_detail_sections([
        dict(n, starts=starts, closes=c.deadline.isoformat(), portal=c.application_link) for n in notes
    ])
    if len(sections) == len(notes) and all(_source(c, n["source_url"]) for n in sections):
        # Only after the unmodified record matches the maintainer review,
        # compare the same topic projection that the directory will render.
        c.reviewed_call = reviewed_facts(browse_candidate(c)), sections


def current_call_notes(c: Candidate) -> list[dict[str, str]]:
    """A later change to the edition, eligibility, prices or quotes voids the whole note."""
    from .record_audit import reviewed_facts

    if not c.reviewed_call or not _eligible(c):
        return []
    key, sections = c.reviewed_call
    return [s.copy() for s in sections] if reviewed_facts(browse_candidate(c)) == key else []
