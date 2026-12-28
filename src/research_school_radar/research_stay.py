"""An application guide and a flexible, project-dependent laboratory stay."""
from __future__ import annotations

from dataclasses import replace
import re

from .date_extraction import _NAMED_DATE, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import _links, visible_programme_html
from .evidence import record_origin
from .financial_evidence import RESEARCH_STAY_AWARD
from .models import Candidate, Page
from .programme_sessions import STAY_LENGTH
from .topic_taxonomy import classify_topics
from .urls import safe_external_url
from .utils import clean_space


_STOP = re.compile(
    r"\b(?:closed|withdrawn|suspended|postponed|cancell?ed|extended|tentative|provisional|no longer|"
    r"waitlist|not (?:yet )?open|remote(?:ly)?|hybrid|virtual|online (?:stay|research|internship)|"
    r"fees?|tuition|must pay|self[- ]funded|limited funding|subject to|not guaranteed|"
    r"(?:housing|travel|funding|support) (?:is |will be )?(?:not|unavailable|limited|conditional))\b", re.I,
)
_LAB = re.compile(
    r"Students taking part in the program spend (\d+) to (\d+) weeks working in a laboratory of the "
    r"([\w -]+) at the (University of [\w -]+), where they have the opportunity to work on a research project [^.]+\."
)


def _body(page: Page, other: Page, deadline, *, application: bool = False) -> str:
    doc = visible_programme_html(page, keep_navigation=True)
    if (len(doc.select("main")) != 1 or _jsonld_events(page.html)
            or other.url not in {u for u, _ in _links(page, soup=doc)}):
        return ""
    main = visible_programme_html(page).select_one("main")
    if not main or len(main.select("h2")) != 1:
        return ""
    text = clean_space(main.get_text(" "))
    if (text not in page.text or _STOP.search(text) or set(re.findall(r"\b20\d\d\b", text)) != {str(deadline.year)}
            or [d for d, _ in _all_deadlines(text)] != [deadline]):
        return ""
    if application:
        forms = [a["href"] for a in main.select("a[href]:not([disabled]):not([aria-disabled=true])")
                 if clean_space(a.get_text(" ")).lower().endswith("submit your application")]
        if len(forms) != 1 or not safe_external_url(forms[0]) or not forms[0].startswith("https://"):
            return ""
    return text


def research_stay(root: Page, details: Page, primary: Candidate, profile: dict) -> Candidate | None:
    """Validate the stay length twice. The allowed visit window is never the stay."""
    due = primary.deadline
    if (not due or primary.source_conflicts or primary.sessions or primary.fee or primary.fee_eur is not None
            or primary.deadline_status != "open" or primary.mode not in {"uncertain", "in-person"}):
        return None
    guide, info = _body(root, details, due, application=True), _body(details, root, due)
    cutoff = re.search(rf"Applications for the Undergraduate Summer Research Internship program are open "
                       rf"until ({_NAMED_DATE}), midnight [A-Z]{{2,5}}", guide)
    if (not cutoff or _safe_parse_date(cutoff[1]) != due or _date_ranges(guide)
            or f"research projects that are being offered for the summer of {due.year}" not in guide
            or not info.startswith(f"Summer Internships for Undergraduates {due.year} ")):
        return None
    periods, lengths, labs = _date_ranges(info), list(STAY_LENGTH.finditer(info)), list(_LAB.finditer(info))
    if len(periods) != 1 or len(lengths) != 1 or len(labs) != 1 or labs[0].groups()[:2] != lengths[0].groups():
        return None
    low, high = map(int, lengths[0].groups())
    start, end, dates = periods[0]
    span = lengths[0][0] + dates + ". However, the minimum duration depends on the specific projects offered each year."
    lab = labs[0]
    centre, university = lab[3], lab[4]
    if (span not in info or not due < start <= end or not start.year == end.year == due.year
            or not low < high <= 16 or high * 7 > (end - start).days + 1
            or university not in root.source.name or centre not in info[:lab.start()]):
        return None
    eligibility = re.search(r"To apply to the program, you need to fulfill the following conditions: "
                            r".{1,2300}?Master's students are unfortunately not eligible to apply\.", info)
    poster = re.search(rf"poster session [^.]*?({_NAMED_DATE})", eligibility[0]) if eligibility else None
    if (not poster or not (day := _safe_parse_date(poster[1])) or not start <= day <= end
            or "full-time undergraduate student" not in eligibility[0]):
        return None
    # Local budget examples are not participation fees or additional benefits.
    costs = re.sub(r"cost of meals [^.]+?CHF \d+ per day; [^.]+?between CHF \d+ and CHF \d+\.", "", info)
    award = RESEARCH_STAY_AWARD.search(info)
    scope = re.search(
        rf"Housing for all students is arranged directly by the {re.escape(centre)}\. "
        r"Local living expenses \(such as meals and local transportation\) are not covered [^.]+\. "
        r"All students must have their own health and accident insurance [^.]+\. "
        r"Insurance costs are not reimbursed [^.]+\.", info,
    )
    if (not award or not scope or f"Financial support {award[0]} {scope[0]}" not in info
            or re.search(r"[€$£]|\b(?:CHF|EUR|USD|GBP)\b", costs + " " + guide)):
        return None
    title = f"{root.source.name} {due.year}"
    topics = classify_topics(title, lab[0], profile.get("preferred_topics", []))
    row = replace(
        primary, title=title, organizer=centre, location=university, mode="in-person", mode_evidence=lab[0],
        duration_days=low * 7, flexible_research_dates=True, duration_evidence=span, summary=lab[0],
        application_link=root.url, deadline_evidence=cutoff[0], eligibility=eligibility[0], target_level="undergraduate",
        funding_available=True, funding_type=["accommodation support", "travel grant"],
        funding_evidence=award[0], funding_scope=scope[0], primary_topics=topics.primary, secondary_topics=topics.secondary,
        topic_keywords=topics.primary + topics.secondary, topic_evidence=topics.evidence,
        evidence_sources={}, evidence_excerpts={},
    )
    for field in ("duration", "mode", "location", "organizer", "eligibility", "target_level", "summary", "funding"):
        record_origin(row, field, details.url)
    for field in ("deadline", "application_link"):
        record_origin(row, field, root.url)
    row.evidence_excerpts["funding_scope"] = scope[0]
    return row
