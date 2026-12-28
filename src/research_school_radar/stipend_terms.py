"""Shared literal award evidence for extraction, benefit flags and bilingual summaries."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .models import Candidate

_AMOUNT = r"\$[1-9]\d*(?:,\d{3})*"
COMPLETION = re.compile(rf"({_AMOUNT}) stipend upon successful completion of the program\b")
COSTS = re.compile(
    r"\bAll costs associated with participation in the (20\d{2}) ([A-Z]+) Cohort "
    r"will be fully covered by ([\w -]{2,70}), including transportation, housing, and meals\."
)
WEEKLY = re.compile(
    rf"Students receive ({_AMOUNT}) weekly stipend, ({_AMOUNT}) weekly for food, "
    rf"up to ({_AMOUNT}) in travel expenses [^.]{{2,100}}, and lodging in the [^.]{{1,40}} dorms\. "
    rf"For the (\d{{1,2}})-week program REU students will be paid a stipend of ({_AMOUNT}) "
    rf"and will be given an additional ({_AMOUNT}) to cover food costs\."
)
GRANT = re.compile(
    rf"Stipend: ({_AMOUNT}) for (\d{{1,2}}) weeks\. Plus free on-campus [^.]{{3,70}} accommodation\. "
    r"Some of the positions will be funded by [^.]{3,200}\. Other applicants [^.]{0,200}will apply for [^.]{1,160}\. "
    r"Department funding may [^.]{5,160}\."
)
LIVING = re.compile(rf"([\w -]{{2,28}}) fellows will receive a stipend of ({_AMOUNT}) to cover summer living expenses")
PAY = re.compile(rf"Participants are compensated approximately ({_AMOUNT}) \(before taxes\) for ([a-z]+) weeks\.")
PAY_MIX = ("The compensation may be all salary or a mixture of salary, housing, "
           "transportation allowance depending on funding source.")
HOUSING = re.compile(
    r"Travel and housing reimbursements vary depending on grant sources\. "
    rf"Housing typically costs about ({_AMOUNT}) for the (?:full period|entire program duration)"
    r"(?: and payments will be accepted in three installments)?\."
)
WEEKS = dict(zip("three four five six seven eight nine ten eleven twelve".split(), range(3, 13)))


def weekly_totals_match(award: re.Match, days: int) -> bool:
    weekly, food, _, weeks, total, meals = (int(n.replace(",", "").lstrip("$")) for n in award.groups())
    return (3 <= weeks <= 16 and abs(days - weeks * 7) <= 2
            and weekly * weeks == total and food * weeks == meals)


@dataclass(frozen=True, slots=True)
class StipendTerms:
    en: str
    zh: str
    accommodation: str = "unknown"
    meals: str = "unknown"
    travel: str = "unknown"
    variable_composition: bool = False


def stipend_terms(c: Candidate) -> StipendTerms | None:
    """Use the published total only when the rest of the recorded offer agrees."""
    # Fee-only projections have no edition against which to verify an award.
    if (not isinstance(c, Candidate) or c.funding_available is not True or "stipend" not in c.funding_type
            or c.fee or c.fee_eur is not None or not c.duration_days or not c.start_date):
        return None
    quote = c.funding_evidence
    if not c.funding_scope and (award := LIVING.fullmatch(quote)) and award[1] in c.title:
        return StipendTerms(f"{award[2]} summer living stipend", f"暑期生活津贴 {award[2]}")
    if not quote or quote.replace(" … ", " ") != c.funding_scope.replace(" … ", " "):
        return None
    first, _, last = quote.partition(" … ")
    if ((costs := COSTS.fullmatch(first)) and (award := COMPLETION.fullmatch(last))
            and int(costs[1]) == c.start_date.year and f"({costs[2]})" in c.title and costs[3] == c.organizer):
        return StipendTerms(
            f"Travel, housing and meals covered · {award[1]} stipend on successful completion",
            f"提供差旅、住宿和餐食 · 顺利完成项目后发放 {award[1]} 津贴",
            "covered", "covered", "offered",
        )
    if (award := WEEKLY.fullmatch(quote)) and weekly_totals_match(award, c.duration_days):
        return StipendTerms(
            f"{award[5]} stipend · {award[6]} food allowance · Campus housing · Travel up to {award[3]}",
            f"津贴 {award[5]} · 餐补 {award[6]} · 提供校内住宿 · 差旅补助上限 {award[3]}",
            "covered", "unknown", "offered",
        )
    if (award := GRANT.fullmatch(quote)) and abs(int(award[2]) * 7 - c.duration_days) <= 2:
        return StipendTerms(
            f"{award[1]} stipend and campus housing · Some applicants must apply separately for funding",
            f"津贴 {award[1]} 和校内住宿 · 部分申请者需另行申请资助",
            "conditional",
        )
    if ((pay := PAY.match(first)) and (housing := HOUSING.fullmatch(last))
            and first[pay.end():] == " " + PAY_MIX
            and 0 <= WEEKS.get(pay[2], 0) * 7 - c.duration_days <= 2):
        return StipendTerms(
            f"Total pay about {pay[1]} before tax, possibly including housing or travel · Housing costs about {housing[1]}",
            f"税前总报酬约 {pay[1]}，可能包含住宿或差旅补贴 · 住宿约 {housing[1]}",
            "conditional", "unknown", "conditional", variable_composition=True,
        )
    return None
