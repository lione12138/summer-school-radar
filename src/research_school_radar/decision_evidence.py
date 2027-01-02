"""Retain a bounded set of additional literal quotations for the existing record audit."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
import re
from typing import Any, Sequence

from .decision_notes import DECISION_KEYS, KINDS, Note, automatic_notes, derive, registered
from .edition_links import registered_single_page, visible_programme_html
from .evidence import document_key, document_owners, evidence_url
from .models import Candidate, Page
from .record_audit import RecordAuditConfig, _missing_applicant_proof, build_evidence_packet
from .site_evidence import _official_evidence
from .utils import clean_space


_OTHER = re.compile(
    r"\b(?:archiv\w*|past|previous|last year|former|alumni|histor\w*|cancelled|sponsors?|"
    r"speakers?|other (?:courses|programmes|schools)|scholarships?|bursaries|grants?|nominations?)\b", re.I,
)
_YEAR = re.compile(r"\b20\d{2}\b")
_GROUP = re.compile(r"\b(?:track|cohort|session|group|option) (?:[a-z]|\d+)\b", re.I)


def _proposals(row: Candidate, page: Page, limit: int) -> dict[str, str]:
    if (not registered_single_page(page) or page.source.source_id != row.registry_id
            or page.source.programme_key != row.programme_key or page.fetched_at > row.deadline
            or any(evidence_url(row, key) != page.url for key in ("duration", "deadline"))):
        return {}
    doc = visible_programme_html(page)
    for node in doc.select("header, aside"):
        node.decompose()
    visible = clean_space(doc.get_text(" ", strip=True))
    year = str(row.start_date.year)
    if (year not in row.duration_evidence or _GROUP.search(visible)
            or any(clean_space(quote) not in visible for quote in (row.duration_evidence, row.deadline_evidence))):
        return {}
    existing = automatic_notes(row, _official_evidence(row))
    options: dict[str, dict[Note, str]] = defaultdict(dict)
    sections = {}
    for node in doc.select("h1,h2,h3,h4,h5,h6,p,li"):
        text = clean_space(node.get_text(" ", strip=True))
        if node.name.startswith("h"):
            level = int(node.name[1])
            sections = {k: v for k, v in sections.items() if k < level}
            sections[level] = text
            continue
        if not text or node.find(["li", "p"]) or node.find_parent("li"):
            continue
        heading = " ".join(sections.values())
        if _OTHER.search(heading) or set(_YEAR.findall(heading)) - {year}:
            continue
        for kind in KINDS:
            if kind in existing:
                continue
            note = derive(row, kind, text)
            if note:
                # A repeated, over-budget or unmatched block still counts against uniqueness.
                options[kind][note] = text if len(text) <= limit and page.text.count(text) == 1 else ""
    return {"decision_" + k: next(iter(values.values())) for k, values in options.items()
            if len(values) == 1 and next(iter(values.values()))}


def retain_decision_evidence(
    rows: list[Candidate], pages: Sequence[Page], config: RecordAuditConfig,
    ai_items: Sequence[dict[str, Any]] | None = None,
) -> None:
    """Change display copies only, never scanner objects or an editorial approval."""
    if not config.enabled:
        return
    owners = document_owners(rows)
    shared = frozenset(key for key, owner in owners.items() if owner is None)
    sources: dict[str, list[Page]] = defaultdict(list)
    for page in pages:
        sources[document_key(page.url)].append(page)
    for index, row in enumerate(rows):
        if (not registered(row) or row.reviewed_call or row.deadline_status != "open" or row.is_past
                or DECISION_KEYS.intersection(row.evidence_excerpts)):
            continue
        key = document_key(row.source_url)
        if owners.get((False, key)) is not row or len(sources[key]) != 1 or sources[key][0].url != row.source_url:
            continue
        proposals = _proposals(row, sources[key][0], config.max_chars_per_snippet)
        if not proposals:
            continue

        def packet(candidate: Candidate) -> list[dict[str, str]]:
            return build_evidence_packet(candidate, pages, ai_items, config, shared_docs=shared)

        baseline = _first_windows(packet(row))
        if row.source_url not in baseline:
            continue
        for field, quote in proposals.items():
            trial = replace(row, evidence_sources={**row.evidence_sources, field: row.source_url},
                            evidence_excerpts={**row.evidence_excerpts, field: quote})
            evidence = packet(trial)
            if _missing_applicant_proof(trial, evidence):
                continue
            # Preserve at least one full context window for each official document.
            if _first_windows(evidence) != baseline:
                continue
            row = trial
        rows[index] = row


def _first_windows(packet: list[dict[str, str]]) -> dict[str, str]:
    windows = {}
    for item in packet:
        if item["kind"] == "official_page":
            windows.setdefault(item["source_url"], item["text"])
    return windows
