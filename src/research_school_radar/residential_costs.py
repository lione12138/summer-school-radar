"""Read the two adjoining cost tables kept by the residential intake collector."""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import TYPE_CHECKING

from .urls import safe_external_url

if TYPE_CHECKING:
    from .models import Candidate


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
