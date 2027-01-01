"""Display verified splits between programme costs and personal expenses."""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import TYPE_CHECKING

from .urls import safe_external_url

if TYPE_CHECKING:
    from .models import Candidate


def matches_project_costs(c: Candidate, section: dict[str, str]) -> bool:
    """Require the same registered edition and both reviewed expense statements."""
    if (c.source_layer != "1" or c.mode != "in-person" or c.application_opens
            or not c.start_date or not c.end_date or section["ends"] != c.end_date.isoformat()
            or not c.programme_key or c.identity_key != f"{c.programme_key}:{c.start_date.year}"
            or c.duration_days != (c.end_date - c.start_date).days + 1 or c.financial_access_status != "unresolved"
            or c.fee_eur is not None or c.funding_available is not False
            or c.funding_scope or c.funding_type or c.financial_note_zh):
        return False
    url = section["source_url"]
    if (not c.registry_id == c.source_url == c.application_link == url
            or any(c.evidence_sources.get(k) != url for k in ("fee", "fee_evidence", "funding_evidence"))
            or c.evidence_sources.get("funding", url) != url
            or c.evidence_excerpts.get("fee", c.fee_evidence) != c.fee_evidence
            or c.evidence_excerpts.get("funding", c.funding_evidence) != c.funding_evidence):
        return False
    # A collector may truncate the following logistics sentence. Both cost
    # statements must be complete, and any continuation must still match.
    return bool(c.fee == c.fee_evidence == section["fee_quote"]
                and re.fullmatch(r"(?:and practical information )?The course fee is fully covered by the "
                                 r"[A-Za-z0-9-]+ and [A-Za-z0-9-]+ projects\.?", c.fee)
                and section["costs_quote"].startswith(c.funding_evidence)
                and c.funding_evidence.startswith(
                    "participants are responsible for their own: Travel and transportation costs Accommodation "
                    "Other dinners and personal expenses Visa application fees, where applicable. "
                    "No scholarships are available to cover these additional costs."))


@dataclass(frozen=True, slots=True)
class SharedAirfare:
    cap: str
    room: str
    nights: int

    @property
    def summary(self) -> tuple[str, str]:
        return (
            f"Round-trip airfare up to {self.cap} and travel insurance · Guest house about {self.room} "
            f"for {self.nights} nights, domestic travel and living costs at your expense",
            f"往返机票最高 {self.cap}，另含旅行保险 · 住宿（{self.nights} 晚约 {self.room}）、境内交通和生活费自理",
        )


_ROUTE = "round-trip airfare between the intern’s place of residence (location of school) and Japan"
_YEN = r"[1-9]\d{0,2}(?:,\d{3}){1,2} JPY"


def shared_airfare(c: Candidate) -> SharedAirfare | None:
    """Require the same edition, host, route, cap and currency on both sides."""
    if (not c.funding_scope.startswith("Costs covered by the participants ") or c.source_layer != "1"
            or not c.registry_id or c.source_conflicts or c.type != "summer_research_programme"
            or c.sessions or not c.start_date or not c.end_date or c.start_date.year != c.end_date.year
            or c.funding_available is not True or c.fee or c.fee_eur is not None or c.fee_evidence
            or c.evidence_excerpts.get("funding_scope") != c.funding_scope
            or c.evidence_excerpts.get("funding", c.funding_evidence) != c.funding_evidence
            or not safe_external_url(c.source_url)
            or any(c.evidence_sources.get(key) != c.source_url for key in ("funding", "funding_scope"))):
        return None
    title = re.fullmatch(r"Summer (?:Research )?Internship\s*\(([A-Z][A-Z0-9-]{2,25})\)", c.title)
    if not title:
        return None
    award = re.fullmatch(
        rf"The {re.escape(title[1])}{c.start_date.year} is not a fully-funded program\. "
        r"The costs will be shared between ([A-Z-]{2,15}) and participants as follows\. Costs supported by \1 "
        rf"The {re.escape(_ROUTE)} \(actual expenses up to ({_YEN})\) Travel insurance",
        c.funding_evidence,
    )
    if not award:
        return None
    costs = re.fullmatch(
        rf"Costs covered by the participants Any amount exceeding {re.escape(award[2])} of the {re.escape(_ROUTE)} "
        rf"Domestic travel expenses Accommodation fee \(approx\. ({_YEN}) for ([1-9]\d?) nights per person\) "
        rf"for {re.escape(award[1])} Guest House Living and miscellaneous expenses", c.funding_scope,
    )
    nights = (c.end_date - c.start_date).days
    if not costs or int(costs[2]) != nights or c.duration_days != nights + 1:
        return None
    return SharedAirfare(award[2], costs[1], nights)
