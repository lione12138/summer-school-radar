"""Read-only, maintainer-checked guidance tied to one complete audited record."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .browse_topics import browse_candidate
from .detail_content import _call_host, duration_binding, has_navigation, normalize_detail_sections
from .edition_links import _usable
from .models import Candidate
from .urls import safe_external_url


_KINDS = {"documents", "references", "context", "audience"}
_FIELDS = {"check", "heading", "heading_zh", "text", "text_zh", "source_url"}
DECISION_KEYS = ("places", "selection", "history", "cost")
_SHORT_FIELDS = {"check", "text", "text_zh", "source_url"}


def _valid_note(c: Candidate, note: object) -> bool:
    if not isinstance(note, dict) or not all(isinstance(v, str) and v.strip() for v in note.values()):
        return False
    if not _source(c, note.get("source_url", "")):
        return False
    if note.get("check") in _KINDS:
        return set(note) == _FIELDS
    if note.get("check") not in DECISION_KEYS or set(note) != _SHORT_FIELDS:
        return False
    en, zh = note["text"], note["text_zh"]
    return bool(len(en) <= 175 and len(zh) <= 90 and re.search(r"[a-zA-Z]", en)
                and re.search(r"[\u4e00-\u9fff]", zh)
                and all(not has_navigation(s) and not re.search(r"[<>\r\n]", s) for s in (en, zh)))


def _portal(c: Candidate) -> bool:
    # Only compare the exact portal in the reviewed record. A login query
    # or booking identifier must never become a citation or a redirect target.
    if _usable(c.application_link):
        return True
    # Reuse the edition validator for a SlideRoom program fragment. The
    # exact portal is part of the fingerprint but cannot be cited as proof.
    if "#" in c.application_link:
        return bool(_call_host(c, c.application_link, portal=True))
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


def _eligible(c: Candidate, *, curated: bool = False) -> bool:
    if (c.sessions or c.source_conflicts or not c.deadline or not c.duration_days
            or not c.deadline_evidence.strip() or not c.duration_evidence.strip()
            or not _usable(c.source_url)):
        return False
    # Manually curated calls have no scanner registry entry. Their form
    # may contain a booking ID, but citations must still pass _source.
    if curated:
        if c.source_layer != "1" or c.registry_id or not c.start_date or not safe_external_url(c.application_link):
            return False
    elif not _portal(c):
        return False
    elif c.source_layer == "discovery":
        if not c.discovery_verified or not c.start_date:
            return False
    elif c.source_layer not in {"1", "1.5", "2"} or not c.registry_id:
        return False
    if not c.start_date:
        return (not c.end_date and c.registry_id == c.source_url and c.source_layer == "1"
                and c.duration_days > 0 and str(c.deadline.year) in c.deadline_evidence)
    return bool(c.end_date and c.deadline < c.start_date <= c.end_date
                and (c.end_date - c.start_date).days + 1 == c.duration_days)


def bind_call_notes(c: Candidate, rules: list[dict], *, curated: bool = False) -> None:
    """Reapply only the current local review. Ambiguous matches fail closed."""
    c.reviewed_call = None
    if not rules or not _eligible(c, curated=curated):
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
    if not all(_valid_note(c, n) for n in notes):
        return
    kinds = [n["check"] for n in notes if n["check"] != "context"]
    if len(kinds) != len(set(kinds)):
        return
    short = [n.copy() for n in notes if n["check"] in DECISION_KEYS]
    if curated and len(short) != len(notes):
        return
    starts = c.start_date.isoformat() if c.start_date else duration_binding(c)
    sections = normalize_detail_sections([
        dict(n, starts=starts, closes=c.deadline.isoformat(), portal=c.application_link)
        for n in notes if n["check"] in _KINDS
    ])
    if len(sections) + len(short) == len(notes):
        # Only after the unmodified record matches the maintainer review,
        # compare the same topic projection that the directory will render.
        c.reviewed_call = reviewed_facts(browse_candidate(c)), sections + short


def current_call_notes(c: Candidate, *, include_short: bool = False) -> list[dict[str, str]]:
    """A later change to the edition, eligibility, prices or quotes voids the whole note."""
    from .record_audit import reviewed_facts

    if not c.reviewed_call:
        return []
    key, sections = c.reviewed_call
    if not _eligible(c, curated=c.source_layer == "1" and not c.registry_id):
        return []
    if reviewed_facts(browse_candidate(c)) != key:
        return []
    return [s.copy() for s in sections if include_short or s["check"] not in DECISION_KEYS]


def reviewed_cost(c: Candidate, *, chinese: bool = False) -> str:
    """Provide a sourced display fallback only. Never populate a fee or a funding tier."""
    if not c.reviewed_call or c.deadline_status != "open" or c.is_past:
        return ""
    for item in current_call_notes(c, include_short=True):
        if item["check"] == "cost":
            return item["text_zh" if chinese else "text"]
    return ""
