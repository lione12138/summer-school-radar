"""Private follow-up hints for empty sources. No candidate or publication decisions."""
from datetime import date
import re
from urllib.parse import urljoin, urlsplit

from .date_extraction import _NAMED_DATE, _OPTIONAL_WEEKDAY, _date_ranges, _safe_parse_date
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
    if _DATE_HINT.search(text):
        return "check_dates"
    if soup:
        for link in soup.select("a[href]:not([aria-disabled=true])"):
            href = link["href"].strip()
            if not href or href.startswith("#") or not _ACTION.fullmatch(clean_space(link.get_text(" "))):
                continue
            try:
                target = urlsplit(safe_external_url(urljoin(page.url, href)))
            except ValueError:
                continue
            if target.scheme == "https" and not target.username and target.path.strip("/"):
                return "application_route"
    return "no_deadline"
