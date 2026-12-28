"""Read an official student call with a visible calendar and expandable sections."""
from __future__ import annotations

from dataclasses import replace
import re

from .date_extraction import _NAMED_DATE, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .disclosures import disclosed_programme_html
from .edition_links import registered_single_page, visible_programme_html
from .fee_extraction import _PRICE, SUPPORTED_FEE_CURRENCIES
from .financial_evidence import AWARD_RESTRICTION
from .models import Page
from .parse import is_excluded_programme
from .utils import clean_space


_SECTIONS = {"Program Overview", "Eligibility & Expectations", "Projects", "Application"}
_WINDOW = re.compile(
    rf"Online Application Period ({_NAMED_DATE}) [-–] ({_NAMED_DATE}) "
    r"((?:[1-9]|1[012]) [ap]\.m\.) ([A-Z]{2,5})(?: \([^()]+\))?"
)
_CURRENCY = "|".join(sorted(SUPPORTED_FEE_CURRENCIES))
_STOP = re.compile(
    r"\b(?:closed|postponed|cancell?ed|withdrawn|sold out|waitlist|fully booked|suspended|filled|"
    r"applications? (?:are |have |has |now )*(?:full|ended|not accepted)|"
    r"no longer(?! accept applications from outside the specified \w+ region)|"
    r"not (?:yet )?(?:open|accepting|available|offered|provided)|extended(?! research)|"
    r"optional|tentative|provisional|remote(?:ly)?|hybrid|virtual(?:ly)?|online|"
    r"company|corporate|job opening|high school|semester program(?:me)?|ph\.?d\.? (?:position|admission)|"
    r"fees?|tuition|self[- ]funded|(?:no|without) (?:stipend|funding|support)|"
    r"limited to|only (?:available |provided )?(?:to|for|if)|competitive (?:funding|award|stipend)|"
    r"restricted to|subject to (?:funding|approval|availability)|funds? exhausted|"
    r"(?:students?|participants?|applicants?) (?:must|will|have to) pay|not (?:mandatory|required))\b", re.I,
)


def _text(node) -> str:
    return clean_space(node.get_text(" "))


def _sections(page: Page) -> dict[str, str]:
    """Only the controlled next sibling is expandable. Keep hidden ancestors and descendants excluded."""
    visible = disclosed_programme_html(page)
    parts = {}
    for head in visible.select(".acdHead"):
        control = head.select(":scope > .acdOpen")
        title = head.select(":scope > h2")
        if len(title) != 1 or len(control) != 1 or _text(control[0]) != "Expand":
            continue
        label = re.sub(r"^\d+\. ", "", _text(title[0]))
        if label not in _SECTIONS:
            continue
        panel = head.find_next_sibling()
        if label in parts or not panel or "acdPanel" not in panel.get("class", []):
            return {}
        body = _text(panel)
        if not body or body not in page.text or re.search(
                r"\b(?:archived?|past edition|previous (?:year|edition)|last year)\b", body, re.I):
            return {}
        parts[label] = body
    return parts if parts.keys() == _SECTIONS else {}


def _calendar(page: Page, parts: dict[str, str]) -> dict:
    main = visible_programme_html(page)
    headings = main.select("h1")
    title, _, host = page.title.partition(" | ")
    if (len(headings) != 1 or title != _text(headings[0]) or title != page.source.name
            or "University" not in host or page.title not in page.text):
        return {}
    tables = [t for t in main.select("table") if _text(t).startswith("Key Dates for ")]
    if len(tables) != 1 or len(rows := tables[0].select("tr")) != 3:
        return {}
    year, window, period = map(_text, rows)
    call = _WINDOW.fullmatch(window)
    if (not call or _text(tables[0]) not in page.text or not period.startswith("Program Period ")
            or len(dates := _date_ranges(period)) != 1):
        return {}
    start, end, raw = dates[0]
    opened, cutoff = map(_safe_parse_date, call.groups()[:2])
    timestamp = f"{call[3]} on {call[2]} ({call[4]})"
    deadline = f"Application Deadline {timestamp}"
    # A separate instruction to referees may restate the student cutoff.
    other = page.text.replace(deadline, "", 1).replace(f"application deadline for applicants is {timestamp}", "")
    if (not opened or not cutoff or not opened < cutoff < start < end or start.year != end.year
            or year != f"Key Dates for {start.year} Program" or period != f"Program Period {raw}"
            or deadline not in parts["Application"] or _WINDOW.search(page.text.replace(window, "", 1))
            or re.search(r"\bapplication deadline (?:for applicants|\d|is|on|has been)", other, re.I)
            or any(d != cutoff for d, _ in _all_deadlines(page.text, start))):
        return {}
    # A required closing symposium is part of the shared programme. Its dates
    # must line up with the headline period and the named laboratory schedule.
    overview = parts["Program Overview"]
    spans = _date_ranges(overview)
    if len(spans) != 2 or _date_ranges(page.text) != [dates[0], *spans]:
        return {}
    (first, last, lab), (meeting, finish, event) = spans
    symposium = re.search(r"\b([A-Z][a-zA-Z -]{2,55}Symposium) " + str(start.year)
                          + r" at [\w -]{2,60}University " + re.escape(event), overview)
    lab_weeks = re.search(r"working full time in the laboratory for (\d{1,2}) weeks", overview)
    # A stated number of lab weeks may include an extra orientation day or two.
    if (first != start or finish != end or not 1 <= (meeting - last).days <= 5
            or not lab_weeks or abs((last - first).days + 1 - 7 * int(lab_weeks[1])) > 2
            or f"{title} {start.year} {lab}" not in overview or not symposium
            or not re.search(r"\brequired [^.]{1,90}" + re.escape(symposium[1].strip()), parts["Eligibility & Expectations"])
            or "Full participation throughout the specified period is mandatory" not in overview):
        return {}
    return dict(title=title, organizer=host, start_date=start, end_date=end, labelled_period=True,
                duration_evidence=period, application_opens=opened, opening_evidence=window,
                deadline=cutoff, deadline_evidence=deadline)


def disclosed_intake(page: Page) -> tuple[Page, dict] | None:
    if not registered_single_page(page) or "acdHead" not in page.html or _jsonld_events(page.html):
        return None
    parts = _sections(page)
    if not parts or not (fields := _calendar(page, parts)):
        return None
    overview, eligibility, projects = (parts[k] for k in ("Program Overview", "Eligibility & Expectations", "Projects"))
    project = re.search(r"Participate fully in the day-to-day life of the research group,"
                        r"[^.]{1,160}laboratory meetings[^.]*\.", eligibility)
    host = fields["title"].split(" ")[0]
    residence = f"Reside in the accommodation provided by {host}"
    cities = set(re.findall(r"\bthe residence in ([A-Z][\w-]+)\.", overview))
    summary = re.search(r"The objective of the program is to provide undergraduate students "
                        r"[^.]{20,500}research experience[^.]*\.", overview)
    audience = re.search(re.escape(fields["title"]) + r" [^.!?]{0,80}applicants must be undergraduate students who: "
                         r"[^.!?]{40,600}will resume undergraduate studies [^.!?]{1,120}after the program ends\.", eligibility)
    if (not project or len(cities) != 1 or not audience or not summary or residence not in eligibility
            or "Applicants may select only one project" not in projects
            or "Host Professor Research Topic" not in projects):
        return None

    # English-language documentation and proof of enrolment refer to the
    # student's current degree. Leave unrelated recruitment signals in place.
    scoped = re.sub(r"\bdegree program(?= (?:is )?(?:not )?taught (?:primarily )?in English\b|"
                    r", and expected period of study\b)", "", page.text, flags=re.I)
    safety = re.sub(r"\b(?:program office will be closed on|official transcript is not available|"
                    r"online (?:application|transcripts|media|"
                    r"[A-Z][a-z]+ language classes)|tuition and scholarships)\b", "", scoped, flags=re.I)
    if is_excluded_programme(scoped) or _STOP.search(safety):
        return None
    grant = re.search(r"Financial Support Accommodation : Accommodation at an off-campus residence [^.]{1,100}"
                      r"will be provided for the duration of the program\..{0,500}"
                      r"The program will provide round-trip airfare [^.]{1,240}\..{0,420}"
                      rf"A stipend of ((?:{_CURRENCY}) [1-9]\d{{0,2}}(?:,\d{{3}})+) "
                      r"will be provided [^.]{1,170}\.", overview)
    insurance = "All participants must arrange their own private health and travel insurance."
    if (not grant or insurance not in overview or AWARD_RESTRICTION.search(grant[0])
            or re.search(r"\b(?:only|selected|limited|conditional|if|competitive|restricted|not guaranteed)\b", grant[0], re.I)
            or re.search(rf"{_PRICE}|¥|\d\s*(?:{_CURRENCY}|yen|euros?|dollars?)\b", scoped.replace(grant[1], "", 1), re.I)):
        return None
    fields.update(programme_confirmed=True, registered_cohort=True, supervised_project_evidence=project[0],
                  location=cities.pop(), mode="in-person", mode_evidence=residence, summary=summary[0], topic_text=overview,
                  eligibility=audience[0], funding_available=True, funding_evidence=grant[0], funding_scope=insurance,
                  funding_type=["stipend", "accommodation support", "travel grant"], fee="", fee_eur=None)
    return replace(page, text=scoped), fields
