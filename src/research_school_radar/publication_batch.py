"""Single decision boundary for scanner records, translated views and offline refresh."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
from typing import Any

from .models import Candidate
from .publication import is_archive_candidate, is_upcoming_candidate, public_tier
from .rank import dedupe_approved
from .decision_notes import DECISION_KEYS
from .run_date import evaluation_date
from .snapshot_validation import validate_audit_scope
from .record_audit import (
    AUDIT_SCHEMA_VERSION, PROMPT_VERSION, audit_operational_failure,
    filter_display_candidates_by_audit, reviewed_facts,
)
from .utils import content_hash

# Bump on changes to the meaning of a publication or verification gate.
POLICY_VERSION = 1


def policy_signature(profile: dict[str, Any]) -> str:
    rules = [POLICY_VERSION, AUDIT_SCHEMA_VERSION, PROMPT_VERSION,
             profile.get("hard_filters", {}), profile.get("financial_access", {})]
    return content_hash(json.dumps(rules, sort_keys=True, default=str))


def publication_channel(row: Candidate) -> str:
    if tier := public_tier(row):
        return tier
    if is_archive_candidate(row):
        return "archive"
    if is_upcoming_candidate(row):
        return "upcoming"
    return ""


def needs_audit(row: Candidate) -> bool:
    return bool(publication_channel(row)) or (row.source_layer == "discovery" and not row.failed_hard_conditions)


def refresh_scope(
    metadata: dict[str, Any], rows: list[Candidate], profile: dict[str, Any],
) -> dict[str, Any]:
    """Migrate old snapshots once, preserving their reach without inventing approvals."""
    if "publication_audit" in metadata:
        proof = metadata["publication_audit"]
        validate_audit_scope(proof)
        if proof["policy"] != policy_signature(profile):
            raise ValueError("Publication policy changed. A full audited scan is required before site replacement.")
        return proof
    generated = metadata.get("generated")
    public, announced = set(), set()
    with evaluation_date(date.fromisoformat(generated) if generated else None):
        for row in rows:
            channel = publication_channel(row)
            if channel == "upcoming":
                announced.add(reviewed_facts(row))
            elif channel:
                public.add(reviewed_facts(row))
    return {"policy": policy_signature(profile), "legacy_public": sorted(public),
            "legacy_announcements": sorted(announced)}


@dataclass(frozen=True)
class PublicationBatch:
    known: list[Candidate]
    snapshot: list[Candidate]
    visible: list[Candidate]
    audit: dict[str, Any] | None


def finalize_publication(
    enriched: list[Candidate], profile: dict[str, Any], *,
    audit_items: list[dict[str, Any]] | None = None, previous: dict[str, Any] | None = None,
) -> PublicationBatch:
    """One admission check for all channels. Keep hidden rows in the internal v2 pool."""
    retained = filter_display_candidates_by_audit(enriched, audit_items)
    proof = previous
    if audit_items is not None:
        approved = {
            item["reviewed_facts"] for item in audit_items
            if item.get("reviewed_facts") and item.get("gate_publication") is False
            and item.get("verdict") in {"pass", "needs_correction"}
            and not any(audit_operational_failure(str(w)) for w in item.get("validation_warnings", []))
        }
        proof = {"policy": policy_signature(profile), "approved": sorted(approved)}
    eligible = [row for row in retained if publication_channel(row)]
    if proof is not None:
        valid = proof.get("policy") == policy_signature(profile)
        def keys(name: str) -> set[str]:
            values = proof.get(name)
            return {key for key in values if isinstance(key, str)} if valid and isinstance(values, list) else set()

        approved = keys("approved")
        legacy = keys("legacy_public")
        announced = keys("legacy_announcements")
        def authorized(row: Candidate) -> bool:
            facts = reviewed_facts(row)
            if facts in approved:
                return True
            if DECISION_KEYS.intersection(row.evidence_excerpts):
                return False
            return facts in legacy or (is_upcoming_candidate(row) and facts in announced)
        eligible = [row for row in eligible if authorized(row)]
    else:
        eligible = [row for row in eligible if not DECISION_KEYS.intersection(row.evidence_excerpts)]
    return PublicationBatch(enriched, retained, dedupe_approved(eligible), proof)
