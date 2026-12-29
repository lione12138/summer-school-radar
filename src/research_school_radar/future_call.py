"""Private follow-up hints for empty sources. No candidate or publication decisions."""
from datetime import date
import re
from urllib.parse import urljoin, urlsplit

from .date_extraction import _MONTH_NAME, _NAMED_DATE, _OPTIONAL_WEEKDAY, _date_ranges, _safe_parse_date
from .edition_links import visible_programme_html
from .models import Page
from .urls import safe_external_url
from .utils import clean_space


# Match only explicitly dated general application cutoffs at a sentence
# boundary. A closed travel grant or a past registration fee is not one.
_CUTOFF = re.compile(
    r"(?:^|[.!?]\s+)(?:the )?(?:application deadline|deadline for (?:all )?application(?: materials)?|"
    r"applications? (?:closed|close))\s*:?\s*(?:is |was )?(?:\d{1,2}:\d\d [ap]\.m\. )?(?:on )?"
    rf"{_OPTIONAL_WEEKDAY}({_NAMED_DATE})\b", re.I,
)
_PENDING = re.compile(
    r"\b(?:register your interest|pre[- ]register(?: now)?|dates to be confirmed.{0,16}interest form|apply soon|"
    r"notify you when applications open|notified when applications open|"
    r"(?:applications?|registration) (?:are |is )?not yet open|(?:registration(?: details)?|application(?: package)? deadline)"
    r"[: ]+(?:tba|to be announced|will (?:follow|be announced)))\b", re.I,
)
_OPENS = re.compile(
    rf"\b(?:open for applications on|applications? (?:will )?open (?:on|from)) ({_NAMED_DATE})\b", re.I,
)
_DATE_HINT = re.compile(
    r"\b(?:applications? (?:window|period|dates?|deadline|closes?|system will be open|"
    rf"(?:are |will be )?(?:accepted until|open (?:from|{_NAMED_DATE}))|must be received by)|"
    r"application form (?:should be submitted |must be submitted )?by|deadline for (?:term|application)|"
    r"submit (?:your |an online )?application (?:form )?by|registration by|will close on|"
    r"send the following materials by|nominations are due by)\b", re.I,
)
_ACTION = re.compile(
    r"(?:apply(?: now| here| for 20\d\d)?|how to apply\b.*|(?:online |student )?application(?: form| portal| info here)?|"
    r"deadlines and application forms|(?:course )?registration|register now)[!. ↗]*", re.I,
)
_STUDENT = re.compile(
    r"\b(?:application deadline|deadline for (?:all )?(?:student )?applications?(?: materials)?|"
    r"applications? (?:for (?:summer )?20\d\d )?(?:are due|due|closed|(?:will )?closes?|(?:are )?(?:now )?open until)|"
    r"apply (?:by|before))"
    rf"\s*:?\s*(?:(?:is|of|by|on) )?{_OPTIONAL_WEEKDAY}({_NAMED_DATE})\b", re.I,
)
_OPENING = re.compile(
    rf"\b(?:open for applications|applications? (?:will )?opens?)\s*:?\s*(?:(?:on|from) )?({_NAMED_DATE})\b", re.I,
)
_CLOSED = re.compile(
    r"\b(?:(?:applications?|registration) (?:are |is |have |has |now |already |been )*"
    r"(?:closed|ended|no longer accepted)|no longer accepting applications)\b", re.I,
)
_SOON = re.compile(r"\b(?:applications?|registration) (?:for the next cycle )?(?:will open|opens?|opening) soon\b", re.I)
_PLANNED = re.compile(
    rf"\bapplication portal (?:for (?:summer )?20\d\d )?is scheduled to (?:be opened|open) "
    rf"(?:by|on) ({_NAMED_DATE})\b", re.I,
)
_LIVE = re.compile(r"\b(?:applications?|registration) (?:are |is )?(?:now open|open now)\b", re.I)
_CUTOFF_DATE = rf"(?:{_NAMED_DATE}|\d{{1,2}}\. {_MONTH_NAME} 20\d{{2}})"
_REGISTRATION = re.compile(rf"\bregistration (?:is )?open until ({_CUTOFF_DATE})\b", re.I)
_OTHER_CUTOFF = re.compile(rf"\bdeadline\s*:\s*({_CUTOFF_DATE})\b", re.I)
_UNCLEAR = re.compile(r"\b(?:applications? (?:are )?due|apply by|deadline\s*:?\s*(?:[a-z]{3,10}\.?\s+)?\d+)\b", re.I)
_SECONDARY = re.compile(
    r"\b(?:financial (?:aid|support)|funding|scholarships?|grants?|bursar(?:y|ies)|travel|visa|fees?|"
    r"early[- ]bird|priority|housing|waivers?|referees?|references?|recommendations?|letters?|"
    r"faculty|mentors?|nominations?|abstracts?|posters?|payments?|proposals?)\b", re.I,
)


def _secondary(text: str, start: int, end: int) -> bool:
    """A role before the label or a qualification after the date can change its meaning."""
    prefix = re.split(r"[.!?;]", text[max(0, start - 55):start])[-1]
    suffix = re.match(r"\s*(?:for\b|to\b|if\b|with\b|[-–(])\s*([^.!?;]{1,42})", text[end:], re.I)
    return bool(_SECONDARY.search(prefix) or (suffix and _SECONDARY.search(suffix[1])))


def _has_route(soup, page: Page, *, student: bool = False) -> bool:
    for link in soup.select("a[href]:not([aria-disabled=true])"):
        href = link["href"].strip()
        label = clean_space(link.get_text(" "))
        if not href or href.startswith("#") or not _ACTION.fullmatch(label):
            continue
        if student:
            context = clean_space(link.parent.get_text(" "))
            index = context.find(label)
            if (_SECONDARY.search(label) or link.has_attr("disabled")
                    or link.find_parent(attrs={"aria-disabled": "true"})
                    or (index >= 0 and _secondary(context, index, index + len(label)))):
                continue
        try:
            target = urlsplit(safe_external_url(urljoin(page.url, href)))
        except ValueError:
            continue
        if target.scheme == "https" and not target.username and target.path.strip("/"):
            return True
    return False


def application_hint(page: Page, today: date) -> str:
    """Classify a single empty-source page. Never infer a missing year or return site content."""
    if page.stale_if_error:
        return "check_call"
    soup = visible_programme_html(page) if page.html else None
    if soup:
        for node in soup.select('head, title, header, aside, [role="navigation"], [role="menu"], '
                                '.menu, #menu, .navbar, .navigation, .nav, [class*="-nav-"], .breadcrumb'):
            node.decompose()
    text = clean_space(soup.get_text(" ") if soup else page.text)

    def general(pattern, source=text):
        return (m for m in pattern.finditer(source) if not _secondary(source, *m.span()))

    cutoffs = set()
    for match in general(_STUDENT):
        # In flattened timelines the date before the label can be its real value.
        if re.search(rf"{_NAMED_DATE}\s*$", text[max(0, match.start()-36):match.start()], re.I):
            return "check_call"
        cutoffs.add(_safe_parse_date(match[1]))
    openings = {_safe_parse_date(m[1]) for m in general(_OPENING)}
    if len(cutoffs) > 1 or len(openings) > 1 or None in cutoffs or None in openings:
        return "check_call"
    due = next(iter(cutoffs), None)
    opens = next(iter(openings), None)
    planned = {_safe_parse_date(m[1]) for m in general(_PLANNED)}
    if planned:
        # "By" is an estimate, not a confirmed first day of application.
        if (len(planned) != 1 or None in planned or opens or min(planned) <= today
                or (due and min(planned) >= due)):
            return "check_call"
    closed = any(general(_CLOSED))
    pending = any(general(_PENDING)) or any(general(_SOON)) or bool(planned or (opens and opens > today))
    if ((due and opens and opens >= due) or (closed and (pending or (due and due >= today)))
            or (pending and due and due < today) or ((closed or pending or (due and due < today)) and any(general(_LIVE)))):
        return "check_call"
    if closed or (due and due < today):
        return "closed_call"
    if pending:
        return "pending_call"
    if due:
        return "student_deadline"
    if soup and _has_route(soup, page, student=True):
        return "application_route"
    other = _STUDENT.sub("", text)
    return "check_call" if any(general(_DATE_HINT, other)) or any(general(_UNCLEAR, other)) else "keywords_only"


def future_call_signal(page: Page, today: date) -> str:
    """Prioritize a page for inspection without assuming an application is open."""
    soup = visible_programme_html(page) if page.html else None
    text = clean_space(soup.get_text(" ")) if soup else page.text
    periods = _date_ranges(text)
    if not any(start >= today for start, _, _ in periods):
        return "check_dates"
    matches = list(_CUTOFF.finditer(text))
    pending = _PENDING.search(text)
    if opening := _OPENS.search(text):
        if (start := _safe_parse_date(opening[1])) and start > today:
            return "pending_call" if not matches else "check_dates"
    if matches:
        cutoff = _safe_parse_date(matches[0][1])
        other = re.search(r"\b(?:financial support|funding|aid|grant|scholarship|bursary|visa|early bird|"
                          r"nominations?|faculty|recommendation|abstract|poster|extended|reopened)\b",
                          text[max(0, matches[0].start() - 45):matches[0].end() + 45], re.I)
        if (len(periods) == len(matches) == 1 and cutoff and cutoff < today
                and not other and not pending and not _DATE_HINT.search(_CUTOFF.sub("", text))):
            return "closed_deadline"
        return "check_dates"
    if pending:
        return "pending_call"
    # A retained button does not reopen a dated registration window. A price
    # deadline or a different round on the same page cannot close it either.
    windows = [m for m in _REGISTRATION.finditer(text) if not _secondary(text, *m.span())]
    if windows:
        cutoffs = {_safe_parse_date(re.sub(r"^(\d{1,2})\. ", r"\1 ", m[1]))
                   for m in [*windows, *_OTHER_CUTOFF.finditer(text)]}
        if (len(periods) == 1 and len(cutoffs) == 1 and None not in cutoffs and cutoffs.pop() < today
                and not _DATE_HINT.search(text) and not _LIVE.search(text)
                and not re.search(r"\b(?:extended|reopened|another round|late registrations?)\b", text, re.I)):
            return "closed_deadline"
        return "check_dates"
    if _DATE_HINT.search(text):
        return "check_dates"
    if soup and _has_route(soup, page):
        return "application_route"
    return "no_deadline"
