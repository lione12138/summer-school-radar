"""Bind a residential undergraduate call in the page banner to its supervised summer cohort."""
from __future__ import annotations

from dataclasses import replace
import re
from urllib.parse import urlsplit

from .attendance import _ADMIN
from .date_extraction import _MONTH_NAME, _RANGE_DAY, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import _usable, registered_single_page, visible_programme_html
from .models import Page
from .parse import is_excluded_programme
from .research_intake import _EXCLUDED
from .stipend_terms import RESIDENTIAL_PAY
from .utils import clean_space


_NAME = re.compile(r"([A-Z][\w-]{1,28}) Undergraduate Research Experiences?")
_ENROLLED = re.compile(
    r"Currently enrolled\*? in a degree program(?:me)?(?: \((?:full-time or part-time|part-time or full-time)\))?"
    r" leading to a (?:baccalaureate|bachelor['’]s) degree\.", re.I,
)
_CONFLICT = re.compile(
    r"[$€£]|\b(?:fees?|tuition|costs?|deposit|must pay|funding|stipend|awards?|unpaid|scholarships?|"
    r"only (?:if|for)|not guaranteed|subject to|depending on|conditional|competitive|limited to|"
    r"deadlines?|applications|application (?:for|closes|opens|period|window)|apply|due|"
    r"closed|closing|full capacity|waiting list|waitlist|no longer|not accepting|rolling admission|"
    r"on[- ]?line|zoom|distance learning|off[- ]site option|work from home|"
    r"(?:other|separate|another|second) (?:programs?|internships?)|"
    r"(?:job|paid|business|marketing|ordinary) internships?|multiple cohorts?)\b", re.I,
)


def _text(node) -> str:
    return clean_space(node.get_text(" ")) if node else ""


def _action(soup, heading, page: Page, host: str) -> str:
    buttons = [a for a in soup.select("a") if re.match(r"Apply\b", _text(a), re.I)]
    if len(buttons) != 1:
        return ""
    button = buttons[0]
    if (heading.parent not in button.parents or not re.fullmatch(r"Apply (?:now|here)!?", _text(button), re.I)
            or button.has_attr("disabled") or "disabled" in button.get("class", [])
            or button.get("aria-disabled") == "true"):
        return ""
    target = button.get("href", "")
    if not _usable(target):
        return ""
    parts = urlsplit(target)
    if re.fullmatch(re.escape(page.url.rstrip("/")) + r"/(?:apply|application)/?", target):
        return target
    # A hosted application must identify both the institution and programme.
    tenant = host.casefold()
    if (parts.netloc == tenant + ".smapply.org"
            and re.fullmatch(rf"/prog/{re.escape(tenant)}_ure_applicants/?", parts.path)):
        return target
    return ""


def _stipend(body, code: str, days: int) -> str:
    # Require the unconditional offer and amount in adjacent elements. A
    # stipend in another programme's list cannot be attached to this call.
    labels = [p for p in body.select("p") if re.fullmatch(
        rf"(?:Students|Participants) participating in the {re.escape(code)} Program(?:me)? receive:", _text(p),
    )]
    if len(labels) != 1 or not (benefits := labels[0].find_next_sibling()) or benefits.name != "ul":
        return ""
    first = _text(benefits.find("li", recursive=False))
    payment = RESIDENTIAL_PAY.fullmatch(first)
    if not payment or abs(int(payment["weeks"]) * 7 - days) > 3:
        return ""
    return _text(labels[0]) + " " + first


def residential_research(page: Page) -> tuple[Page, dict] | None:
    if (not registered_single_page(page) or not _usable(page.url)
            or not _NAME.search(page.source.name) or _jsonld_events(page.html)):
        return None
    soup = visible_programme_html(page)
    # Sitewide notices can withdraw an otherwise valid call.
    if any(re.search(r"\b(?:URE|applications?|internships?|deadline|stipend|fees?)\b", _text(h), re.I)
           for h in soup.select("header")):
        return None
    for node in soup.select('header, [role="navigation"], #mobile-menu'):
        node.decompose()
    if len(soup.select("h1")) != 1 or len(soup.select("main")) != 1:
        return None
    heading, body = soup.h1, soup.main
    title = _text(heading)
    name = _NAME.fullmatch(title)
    if not name or _text(body.h2) != title + " (URE)" or len(body.select("h2")) != 1:
        return None
    host = name[1]
    code = host + " URE"
    if (not page.source.name.startswith(host + " ") or not page.title.startswith((code + " ", title))
            or not re.search(r"\b(?:laboratory|institute|university|college|research cent(?:er|re))\b",
                             page.source.name, re.I)
            or not (action := _action(soup, heading, page, host))):
        return None
    # The year belongs to the same application sentence, never the fetch date.
    call = _text(heading.find_next_sibling())
    match = re.fullmatch(
        rf"Applications for the (20\d\d) {re.escape(code)} program(?:me)? are (?:now )?open,? and "
        rf"(?:are )?due ({_MONTH_NAME} {_RANGE_DAY})\.?", call,
    )
    if not match or not (deadline := _safe_parse_date(f"{match[2]}, {match[1]}")):
        return None
    text = _text(body)
    visible = _text(soup)
    ranges = _date_ranges(text)
    if (len(ranges) != 1 or _date_ranges(page.text) != ranges or _all_deadlines(page.text)
            or set(re.findall(r"\b20\d\d\b", visible + " " + page.url)) != {match[1]}):
        return None
    start, end, span = ranges[0]
    days = (end - start).days + 1
    if (not deadline < start <= end or start.year != end.year or start.year != deadline.year
            or not 21 <= days <= 112 or not any(re.fullmatch(
                rf"(?:The )?{re.escape(code)} Summer (?:season|program(?:me)?) will run from {re.escape(span)}\.?",
                _text(p)) for p in body.select("p"))):
        return None

    supervised = re.compile(
        r"\bThis program(?:me)? offers a residential research experience for undergraduates "
        r"(?:and is designed to provide hands-on opportunities to participate in scientific research )?"
        rf"under the (?:mentorship|supervision) of {re.escape(host)} (?:scientists|researchers|faculty)\.",
    )
    projects = [supervised.match(_text(p)) for p in body.select("p")
                if re.search(r"\b(?:Interns|Students|Participants) will participate in "
                             r"(?:scientific|research) projects\b", _text(p))]
    if len(projects) != 1 or not (project := projects[0]):
        return None
    labels = [h for h in body.select("h2,h3,h4") if _text(h) == "Eligibility"]
    if len(labels) != 1 or not (criteria := labels[0].find_next_sibling()) or criteria.name != "ul":
        return None
    eligibility = _text(criteria)
    enrolled = [item for item in criteria.select("li") if _ENROLLED.fullmatch(_text(item))]
    if len(enrolled) != 1 or any((s, e) != (start, end) for s, e, _ in _date_ranges(eligibility)):
        return None
    # Preserve all eligibility restrictions. Only the exact enrolment prerequisite
    # is removed from the text used by the degree-recruitment veto.
    requirement = _text(enrolled[0])
    scoped = call + " " + clean_space(text.replace(requirement, "", 1))
    if is_excluded_programme(visible.replace(requirement, "", 1)) or not (award := _stipend(body, code, days)):
        return None
    # Check beyond main for competing calls and changed terms. A housing
    # allowance in the offer does not establish the teaching location.
    rest = visible.replace(call, "", 1).replace(award, "", 1)
    rest = re.sub(r"\bApply (?:now|here)!?", "", rest, count=1, flags=re.I)
    rest = re.sub(r"\bor a housing stipend \([\w -]+\)\.", "", rest, count=1)
    rest = rest.replace("This info session will be held via Zoom.", "")
    if (_EXCLUDED.search(rest) or _CONFLICT.search(_ADMIN.sub("", rest))
            or any(q not in page.text for q in (eligibility, title, call, project[0], award, span))):
        return None
    return replace(page, text=scoped), dict(
        title=title, programme_confirmed=True, registered_cohort=True, labelled_period=True,
        supervised_project_evidence=project[0], start_date=start, end_date=end, duration_evidence=span,
        application_link=action, deadline=deadline, deadline_evidence=call, eligibility=eligibility,
        mode="in-person", mode_evidence=project[0], summary=project[0],
        funding_available=True, funding_type=["stipend"], funding_evidence=award, funding_scope=award,
    )
