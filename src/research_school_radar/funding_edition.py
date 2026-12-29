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


_MENU_LABEL = re.compile(r"\bawards (?:and|&) scholarships\b", re.I)
_OTHER_AWARD = re.compile(
    r"[$€£]|\b(?:(?:USD|EUR|GBP|CAD|AUD)\s?\d+|stipends?|scholarships?|financial (?:aid|support)|funding|bursaries)\b",
    re.I,
)


def _scholarship_menu(quote: str) -> bool:
    """A navigation label can look like an award verb to the text extractor."""
    return bool(_MENU_LABEL.search(quote)
                and re.search(r"\b(?:log ?in|directory|menu|search|skip to main content)\b", quote, re.I)
                and not _OTHER_AWARD.search(_MENU_LABEL.sub("", quote))
                and not re.search(r"\b(?:receive|available|offered|provided|awarded|limited|eligible|"
                                  r"only|no|not|may|must)\b", quote, re.I))


STIPEND_PACKAGE = re.compile(
    rf"(?:The )?(?:students|participants|fellows) will receive (?P<pay>{_AMOUNT}) towards? stipend and expenses\. "
    rf"We will provide free on-campus housing and will pay up to (?P<travel>{_AMOUNT}) for travel expenses\.", re.I,
)


def _paragraph_award(doc, page: Page, span: str, deadline: str, year: int) -> tuple[str, list[str]] | None:
    """Keep the entire package, including any expense component and travel cap."""
    headings = [h for h in doc.find_all(_HEADING) if _OTHER_AWARD.search(clean_space(h.get_text(" ")))]
    if len(headings) != 1:
        return None
    support, = headings
    heading = clean_space(support.get_text(" "))
    if not re.fullmatch(r"Stipends?(?:, (?:Room|Housing),? and Travel)?|Financial Support|Funding", heading, re.I):
        return None
    section = _section(support)
    if len(section) != 1 or section[0].name != "p":
        return None
    quote = clean_space(section[0].get_text(" "))
    if not STIPEND_PACKAGE.fullmatch(quote) or quote not in page.text:
        return None
    # The deadline may be in an application tab. The teaching dates must
    # actually introduce this section, not appear only on a neighbouring tab.
    visible = clean_space(doc.get_text(" "))
    block = clean_space(support.parent.get_text(" "))
    if (visible.count(deadline) != 1 or visible.count(span) != 1
            or span not in block.partition(heading)[0] or set(_YEAR.findall(block)) != {str(year)}
            or _OTHER_AWARD.search(_MENU_LABEL.sub("", visible.replace(f"{heading} {quote}", "", 1)))):
        return None
    return quote, ["stipend", "accommodation support", "travel grant"]


def current_award(page: Page, period: tuple[date, date, str], cutoff: tuple[date, str],
                  previous: str) -> tuple[str, list[str]] | None:
    """Only replace a stale award or navigation noise on a fresh registered programme."""
    from .edition_links import registered_single_page, visible_programme_html

    start, end, span = period
    deadline, deadline_text = cutoff
    stale = funding_edition_conflict(previous, start, end)
    if not stale and not _scholarship_menu(previous):
        return None
    if (not registered_single_page(page) or not deadline < start <= end
            or start.year != end.year or str(start.year) not in span):
        return None
    doc = visible_programme_html(page)
    if any(set(_YEAR.findall(h.get_text(" "))) - {str(start.year)} for h in doc.select("h1")):
        return None
    if not stale:
        return _paragraph_award(doc, page, span, deadline_text, start.year)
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
