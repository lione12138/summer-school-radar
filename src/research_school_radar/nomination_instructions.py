"""Reviewed departmental submission steps for the SLMath 2027 call."""
from __future__ import annotations

from datetime import date

from .collector_north_america import SLMATH_CONTENT
from .models import Candidate
from .nomination_evidence import _LEGACY_NOTICE, verified_nomination_source


def nomination_instructions(candidate: Candidate) -> tuple[str, str, str] | None:
    """The official menu explains the form. The linked notice dates the call."""
    sources = candidate.evidence_sources
    # How to Apply and Selection Process were checked against the menu that
    # links the 30 November revision. A PDF alone does not establish the steps.
    if (sources.get("nomination_menu") != SLMATH_CONTENT
            or sources.get("nomination_notice") != _LEGACY_NOTICE
            or sources.get("funding_scope") != SLMATH_CONTENT
            or not candidate.evidence_excerpts.get("funding_scope", "").endswith(
                "Graduate students must be nominated by their Director of Graduate Studies.")
            or candidate.sessions or candidate.source_conflicts or candidate.deadline_status != "open"
            or candidate.application_opens != date(2026, 12, 7) or candidate.deadline != date(2027, 2, 1)
            or not verified_nomination_source(candidate, _LEGACY_NOTICE)):
        return None
    return (
        "Give your department your name, email and chosen summer school early. The director submits a ranked "
        "list online by 1 February 2027. Places fill in order of receipt. Full schools may waitlist nominees.",
        "请尽早把姓名、联系邮箱和拟参加的暑校名称交给院系。研究生培养负责人在线提交排序后的提名名单，"
        "截止日为 2027 年 2 月 1 日。各暑校按收到提名的先后顺序录取，满额后可候补。",
        candidate.source_url,
    )
