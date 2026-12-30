"""Checklist summaries for dated, complete instructions on a single registered call."""
from __future__ import annotations

import re
from datetime import date

from .models import Candidate


_Notes = list[tuple[str, str, str]]
_FORM = (
    "You will need to fill out the online application form (click APPLY NOW ) . "
    "Please prepare and upload the following documents to complete your application: "
    "Latest academic transcript issued by the home institution A personal statement explaining your "
    "academic background and why you are interested in joining the selected research project(s) "
    "Resume One recommendation letter Copy of Passport Data Page Provisional Acceptance Form "
    "(only if your proposed supervisor is not shown in the Project & Supervisor page, click HERE to download the file)"
)
_PAPERS = re.compile(
    r",? ?and should include: a\) an abstract of the paper that will be presented \(up to ([1-9]\d{1,3}) words\); "
    r"b\) a summary of the PhD thesis project or current research \(up to ([1-9]\d?) pages\); "
    r"c\) a brief CV \(one page\)\."
)


def dated_notes(row: Candidate, text: str) -> _Notes | None:
    """None delegates to the ordinary parser. A changed or ambiguous request must not fall through."""
    if not text.startswith(("The application deadline has been extended to ",
                            "The application deadline for the ", "Applications have to be sent by email ")):
        return None
    cutoff = row.deadline
    if (not cutoff or not row.start_date or not row.deadline_evidence or row.sessions or row.source_conflicts
            or not cutoff < row.start_date or cutoff.year != row.start_date.year
            or row.deadline_evidence not in text):
        return []
    stamp = f"{cutoff:%B} {cutoff.day}, {cutoff.year}"
    if text.startswith("The application deadline has been extended to "):
        # An ordinal in <sup> can leave the scanner's shorter cutoff without
        # the year. Require the year and matching weekday in the full quote.
        label = f"The application deadline has been extended to {cutoff:%A}, {stamp} "
        clean = re.sub(r"(?<=\d) ?(?:st|nd|rd|th) ?(?=,)", "", text).replace("）", ")")
        if clean != label + _FORM or not text.startswith("The " + row.deadline_evidence):
            return []
        return [
            ("documents", "Online form · Latest home institution transcript · Personal statement on background "
             "and project choice · CV · Passport data page · Provisional acceptance form only for an unlisted supervisor",
             "在线申请表 · 原校最新成绩单 · 个人陈述（学术背景与选题理由） · 简历 · 护照资料页 · "
             "仅在拟选导师未列入名单时提交预接收表"),
            ("references", "1 recommendation letter", "1 封推荐信"),
        ]
    if text.startswith("Applications have to be sent by email "):
        prefix = row.deadline_evidence
        if not re.fullmatch(
            r"Applications have to be sent by email (?:\( This email address is being protected from spambots\. "
            rf"You need JavaScript enabled to view it\. \) )?by {stamp}", prefix,
        ) or not text.startswith(prefix):
            return []
        if paper := _PAPERS.fullmatch(text[len(prefix):].strip()):
            return [("documents", f"Email a paper abstract (up to {paper[1]} words), PhD project or current "
                     f"research summary (up to {paper[2]} pages) and one-page CV",
                     f"邮件提交报告摘要（不超过 {paper[1]} 词）、博士课题或当前研究概述（不超过 {paper[2]} 页）"
                     "和 1 页简历")]
        return []
    # A later letter deadline leaves the application cutoff in place.
    match = re.fullmatch(
        rf"The application deadline for the {cutoff.year} program is {stamp}\. Applications must be submitted "
        rf"by (1[0-2]|[1-9]):([0-5]\d) ([ap]m) EST on {cutoff:%B} {cutoff.day}, but recommenders may submit their letters "
        rf"through {cutoff:%B} ([1-9]|[12]\d|3[01])\.", text,
    )
    evidence = row.deadline_evidence.removeprefix("The ").removesuffix(".")
    if not match or evidence != f"application deadline for the {cutoff.year} program is {stamp}":
        return []
    try:
        later = date(cutoff.year, cutoff.month, int(match[4]))
    except ValueError:
        return []
    if not cutoff < later < row.start_date:
        return []
    hour = int(match[1]) % 12 + (12 if match[3] == "pm" else 0)
    return [("references", f"Letters through {later:%B} {later.day}, {later.year} · "
             f"Application due {stamp} at {match[1]}:{match[2]} {match[3]} EST",
             f"推荐信可提交至 {later.year} 年 {later.month} 月 {later.day} 日，"
             f"申请仍于 {cutoff.month} 月 {cutoff.day} 日 {hour:02}:{match[2]}（美国东部标准时间）截止")]


def material_notes(candidate: Candidate, quote: str) -> _Notes | None:
    if quote != candidate.evidence_excerpts.get("application_materials"):
        return None
    notes = dated_notes(candidate, quote)
    if notes is not None and (candidate.source_layer != "1" or not candidate.programme_key
                              or candidate.evidence_sources.get("application_materials") != candidate.source_url):
        return []
    return notes
