"""Concise, bilingual decision guidance. These notes never alter eligibility or financial tiers."""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Iterable

from .decision_costs import cost_note
from .decision_places import places_note
from .decision_selection import history_note, selection_note
from .evidence import evidence_url
from .funding_edition import funding_evidence_problem
from .models import Candidate
from .nomination_evidence import verified_nomination_source
from .urls import safe_external_url
from .utils import clean_space


KINDS = ("places", "selection", "cost", "history")
DECISION_FIELDS = tuple("decision_" + k for k in KINDS)
DECISION_KEYS = frozenset(DECISION_FIELDS)
Note = tuple[str, str]
Claim = tuple[str, str, str]
_YEAR = re.compile(r"\b20[0-9]{2}\b")


def can_derive(row: Candidate) -> bool:
    return bool(row.start_date and row.end_date and row.deadline and row.deadline <= row.start_date <= row.end_date
                and row.duration_evidence.strip() and row.deadline_evidence.strip()
                and not row.source_conflicts and not row.failed_hard_conditions
                and row.source_url.startswith("https://") and safe_external_url(row.source_url))


def derive(row: Candidate, kind: str, text: str) -> Note | None:
    if not row.start_date or not text or len(text) > 3500 or re.search(r"<[^>]*>", text):
        return None
    if kind == "history":
        # Do not transfer a named predecessor or a different programme's figures.
        named = re.search(r"\b([A-Z]{2,8}-[A-Z]{1,5}) 20\d\d welcomed\b", text)
        if named and named[1] not in row.title:
            return None
        note = history_note(text, row.start_date.year)
    else:
        if set(_YEAR.findall(text)) - {str(row.start_date.year)}:
            return None
        note = {"places": places_note, "cost": cost_note, "selection": selection_note}[kind](text)
    if note and len(note[0]) <= 180 and len(note[1]) <= 90:
        return note
    return None


def registered(row: Candidate) -> bool:
    return bool(can_derive(row) and not row.sessions and row.source_layer == "1" and row.programme_key
                and row.identity_key and row.registry_id == row.source_url)


def decision_quotes(row: Candidate) -> list[Claim]:
    """Read only attributable, complete quotations from the display copy."""
    if not DECISION_KEYS.intersection(row.evidence_excerpts) or not registered(row):
        return []
    claims = []
    for key in DECISION_FIELDS:
        quote = row.evidence_excerpts.get(key, "")
        if (quote and row.evidence_sources.get(key) == row.source_url and quote == clean_space(quote)
                and derive(row, key.removeprefix("decision_"), quote)):
            claims.append((key, row.source_url, quote))
    return claims


def _existing(row: Candidate, evidence: dict) -> Iterable[Claim]:
    """Use the original field, never the editorial summary or translated description."""
    from .application_conditions import same_host_source

    for field, value in (
        ("funding", row.funding_evidence), ("fee", row.fee_evidence),
        ("funding_scope", row.evidence_excerpts.get("funding_scope")),
        ("mode", row.mode_evidence), ("eligibility", row.eligibility),
    ):
        if not value or (field == "funding" and funding_evidence_problem(row)):
            continue
        origin = evidence_url(row, field)
        item = evidence.get(field, {})
        if field == "eligibility":
            if (row.source_layer not in {"1", "1.5"} or row.registry_id != row.source_url
                    or row.evidence_sources.get(field) != origin
                    or row.evidence_excerpts.get(field, value) != value):
                continue
        elif field == "funding_scope":
            if value != row.funding_scope or row.evidence_sources.get(field) != row.source_url:
                continue
        elif item.get("text") != value.strip() or item.get("url") != origin:
            continue
        if origin != row.source_url:
            same = field == "eligibility" and same_host_source(row, origin)
            # A verified nomination window alone cannot establish financial support.
            notice = (field == "funding" and row.funding_available is True
                      and all(row.evidence_sources.get(k) == origin for k in
                              ("funding", "funding_evidence", "funding_type", "funding_available"))
                      and verified_nomination_source(row, origin))
            if not (same or notice):
                continue
        kinds = {"eligibility": ("selection",), "mode": ("places",), "funding": ("cost", "places", "selection")}
        for kind in kinds.get(field, ("cost",)):
            if row.sessions and (kind != "places" or "each session" not in value.lower()):
                continue
            yield kind, origin, value


def automatic_notes(row: Candidate, evidence: dict) -> dict[str, Claim]:
    """Avoid choosing arbitrarily between different statements about the same item."""
    if not can_derive(row):
        return {}
    options: dict[str, dict[Note, str]] = defaultdict(dict)
    for kind, origin, text in _existing(row, evidence):
        if note := derive(row, kind, text):
            options[kind].setdefault(note, origin)
    for field, origin, text in decision_quotes(row):
        kind = field.removeprefix("decision_")
        if note := derive(row, kind, text):
            options[kind].setdefault(note, origin)
    return {key: (*note, origin) for key, values in options.items() if len(values) == 1
            for note, origin in values.items()}
