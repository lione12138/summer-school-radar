"""Bind a participant award to the dated call, without borrowing an old FAQ."""
from __future__ import annotations

from datetime import date
import re

from .models import Candidate, Page
from .utils import clean_space


_YEAR = re.compile(r"(?<![$£€])\b20\d{2}\b")
_AWARD_PERIOD = re.compile(
    r"\bfor (?:the )?20\d{2} (?:(?:spring|summer|autumn|fall|winter) )?"
    r"(?:(?:research|training) )?(?:program(?:me)?|school|cohort|edition)\b"
    r"|\b(?:stipend|scholarship|grant|award) for 20\d{2} (?:is|was|will be)\b", re.I,
)


def funding_edition_conflict(quote: str, start: date | None, end: date | None) -> bool:
    """A single explicit award year conflicts with a single known programme year."""
    if not start or not end or start.year != end.year or "20" not in quote:
        return False
    text = clean_space(quote)
    years = set(_YEAR.findall(text))
    return (len(years) == 1 and str(start.year) not in years and bool(_AWARD_PERIOD.search(text))
            and not re.search(r"\b20\d{2}\s*[/–-]\s*\d{2}\b", text))


_HEADING = re.compile(r"h[1-6]")
_INTRO = re.compile(
    r"(?:Students accepted to the (?-i:[A-Z][A-Z0-9-]{1,12} )?program(?:me)?|(?:accepted|admitted) (?:students|participants)) "
    r"will receive the following (?:financial support|benefits):", re.I,
)
_AMOUNT = r"(?:[$£€]|USD |EUR |GBP )[1-9]\d*(?:,\d{3})*(?:\.\d{1,2})?"
_WEEKLY = _AMOUNT + r"(?:/(?:wk|week)| per week)"
_BENEFITS = {
    "stipend": re.compile(rf"Stipend of {_WEEKLY}(?: \(with the final paycheck (?:dispersed|disbursed) "
                          r"upon receipt of the final research paper\))?\.?", re.I),
    "travel grant": re.compile(rf"Travel (?:cost )?support \(up ?to {_AMOUNT}\)\.?", re.I),
    "accommodation support": re.compile(r"(?:(?!(?i:no|not|optional|limited) )[A-Z][\w-]+ (?:of )?){0,8}"
                                        r"(?:[Dd]ormitory|[Oo]n-campus) housing\.?"),
    "meal support": re.compile(rf"(?:Food|Meal) allowance {_WEEKLY}\.?", re.I),
}
_PROJECT_COST = re.compile(
    rf"{_AMOUNT} is provided to support each student['’]s research project and is paid to vendors "
    r"on requests from mentors\.", re.I,
)


def funding_evidence_problem(item: Candidate) -> str:
    """Do not display stale benefits or a project budget as participant support."""
    if item.funding_available is True:
        if funding_edition_conflict(item.funding_evidence, item.start_date, item.end_date):
            return "funding evidence refers to another edition"
        if _PROJECT_COST.search(item.funding_evidence):
            return "funding evidence includes project costs paid to vendors"
    return ""


def _section(heading) -> list:
    items = []
    for node in heading.next_siblings:
        if node.name is None:
            if str(node).strip():  # Do not silently drop a free-standing condition.
                return []
            continue
        if _HEADING.fullmatch(node.name):
            break
        items.append(node)
    return items


def current_award(page: Page, period: tuple[date, date, str], cutoff: tuple[date, str]) -> tuple[str, list[str]] | None:
    """Require adjacent dates and support sections on the same fresh registered programme."""
    from .edition_links import registered_single_page, visible_programme_html

    start, end, span = period
    deadline, deadline_text = cutoff
    if (not registered_single_page(page) or not deadline < start <= end
            or start.year != end.year or str(start.year) not in span):
        return None
    doc = visible_programme_html(page)
    if any(set(_YEAR.findall(h.get_text(" "))) - {str(start.year)} for h in doc.select("h1")):
        return None
    headings = [h for h in doc.find_all(_HEADING) if clean_space(h.get_text(" ")).lower() == "financial support"]
    if len(headings) != 1:
        return None
    support, = headings
    dates = support.find_previous_sibling(_HEADING)
    if not dates or not re.fullmatch(r"Program(?:me)? dates", clean_space(dates.get_text(" ")), re.I):
        return None
    calendar = clean_space(" ".join(node.get_text(" ") for node in _section(dates)))
    if (span not in calendar or deadline_text not in calendar
            or set(_YEAR.findall(calendar)) - {str(start.year), str(deadline.year)}):
        return None
    section = _section(support)
    if len(section) != 2 or section[1].name not in {"ol", "ul"}:
        return None
    intro = clean_space(section[0].get_text(" "))
    if not _INTRO.fullmatch(intro):
        return None
    lines = [clean_space(li.get_text(" ")) for li in section[1].find_all("li", recursive=False)]
    if clean_space(section[1].get_text(" ")) != " ".join(lines):
        return None
    # A project budget paid directly to vendors is not cash for participants.
    if lines and _PROJECT_COST.fullmatch(lines[-1]):
        lines.pop()
    labels = []
    for line in lines:
        label = next((key for key, pattern in _BENEFITS.items() if pattern.fullmatch(line)), None)
        if not label or label in labels:
            return None
        labels.append(label)
    quote = " ".join([intro, *lines])
    if "stipend" not in labels or quote not in page.text:
        return None
    return quote, labels
