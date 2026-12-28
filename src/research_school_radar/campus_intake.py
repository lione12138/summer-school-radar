"""Reconcile a university's structured student call with its supervised work and benefits."""
from __future__ import annotations

from dataclasses import replace
from datetime import date
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .date_extraction import (
    _all_deadlines, _date_ranges, _MONTH_NAME, _NAMED_DATE, _RANGE_DAY, _safe_parse_date,
    _season_endpoints, _WEEKDAY,
)
from .edition_links import _links, _usable, _words
from .models import Page
from .parse import is_excluded_programme
from .research_intake import _application, _EXCLUDED
from .reu_intake import _STOP
from .stipend_terms import CAMPUS_SUPPORT, COMPETITIVE_BOARD, LAB_HOUSING, WEEKS
from .utils import clean_space


_RESTRICTION = re.compile(
    r"\b(?:no longer|unavailable|unpaid|not guaranteed|may (?:receive|qualify)|limited to|"
    r"subject to|conditional|only if|if eligible|competitive (?:grant|stipend)|"
    r"(?:past|previous|former|prior|optional) (?:benefits?|awards?|stipends?|housing)|"
    r"not (?:offered|provided|available|paid)|(?:apply|applications?) (?:separately|closed)|"
    r"limited (?:housing|funding)|only (?:some|selected)|not all|for eligible students|"
    r"alternative dates|online|hybrid|virtual|remote|cancelled|canceled)\b", re.I,
)
_CLOSED = re.compile(
    r"\b(?:applications?|registration|programme?|positions?) (?:are |is |has |have |now |been )*"
    r"(?:withdrawn|closed|filled|cancelled|canceled|suspended|postponed)\b|\bno longer accepting\b", re.I,
)
_UNCONFIRMED = ("The lab expects to offer paid summer research positions. "
                "On-campus housing and housing funding are not guaranteed.")


def _lab(body, text: str, page: Page, span: str, due: str, days: int) -> dict:
    """A structured start/end pair is only a calendar, not proof of residence."""
    name, _, host = page.title.rpartition(" | ")
    heading = name.partition(" | ")[0]
    lists = [clean_space(node.get_text(" ")) for node in body.select("ul, ol")]
    schedules = [s for s in lists if span in s]
    if (not host.endswith(" University") or not page.source.name.startswith(host + " ")
            or not heading or heading not in text or not span.startswith("Program Start Date:")
            or len(schedules) != 1 or not (length := re.fullmatch(
                re.escape(span) + r" Program Length: (\d{1,2}) weeks " + re.escape(due), schedules[0]))
            or abs(int(length[1]) * 7 - days) > 2):
        return {}
    task = re.search(
        r"\b(?:The program matches participants with faculty mentors from [^.]{3,580}\. "
        r"Participants will be trained to conduct team-based research through participation in collaborative projects [^.]{4,95}"
        r"|Summer researchers in the [\w -]{2,72} Laboratory will work with a graduate student mentor "
        r"and Professor [\w -]{3,70} to investigate [^.]{5,135})\.", text,
    )
    if not task or re.search(r"\b(?:only|previously|not|optional|never)\b[^.]{0,48}$", text[:task.start()], re.I):
        return {}
    fields = dict(organizer=host, supervised_project_evidence=task[0], summary=task[0])
    if _UNCONFIRMED in text:
        return dict(fields, attendance_unconfirmed=True, funding_available=None,
                    funding_evidence=_UNCONFIRMED, funding_type=[], funding_scope="")
    awards = [m for p in body.select("p") if (m := LAB_HOUSING.fullmatch(clean_space(p.get_text(" "))))]
    if len(awards) != 1 or not awards[0]["weeks"]:
        return {}
    award, = awards
    weeks = award["weeks"]
    count = int(weeks) if weeks.isdigit() else WEEKS.get(weeks)
    if count != int(length[1]) or host not in task[0] or f"Additional Information: {award[0]}" not in text:
        return {}
    audience = re.search(r"\b[A-Z]{2,20} is a summer research experience [^.]{2,440} majoring in [^.]{3,350}\.", text)
    if audience:
        fields["eligibility"] = audience[0]
    return dict(fields, location=host, mode="in-person", mode_evidence=award[0], funding_evidence=award[0])


def _residential(body, text: str, span: str, days: int, name: str) -> dict:
    """The lab and paid housing must be in the same dated benefits list."""
    task = re.search(
        r"\bProgram benefits ((\w+) weeks of mentored, full-time research in an? ([\w-]+) research lab) \("
        + re.escape(span) + r"\) ", text,
    )
    if not task or abs(WEEKS.get(task[2].lower(), 0) * 7 - days) > 2:
        return {}
    campus = task[3]
    award = LAB_HOUSING.match(text, task.end())
    audience = re.search(r"\bThe program is open to [^.]{15,400}\.", text)
    overview = re.search(r"\bThe [\w -]{4,95} \([A-Z-]+\) Summer Scholars program, [^.]{8,280}\.", text)
    labels = {clean_space(h.get_text(" ")) for h in body.select("h1")}
    if (not award or not award["summer"] or not audience or campus not in audience[0]
            or f"residential summer research program for {campus} undergraduate students" not in text
            or len(labels) != 1 or not name.endswith(" " + next(iter(labels)))
            or not any(clean_space(item.get_text(" ")) == award[0] for item in body.select("li"))
            or not any(f"{task[1]} ({span}) {award[0]}" in clean_space(ul.get_text(" "))
                       for ul in body.select("ul, ol"))):
        return {}
    return dict(organizer=campus, location=campus, eligibility=audience[0], mode="in-person",
                mode_evidence=task[1], supervised_project_evidence=task[1], summary=overview[0] if overview else task[1],
                funding_evidence=award[0])


def _stay(text: str, span: str, name: str, start: date, end: date, deadline: date) -> dict:
    host = re.search(r"Spend your summer doing research at ([\w& -]{3,80} University) " + re.escape(span), text)
    statement = re.search(
        r"From (\w+ \d{1,2}) through (\w+ \d{1,2}), you'll stay in ([\w -]+, [\w -]+), "
        r"and work in a research lab alongside faculty[^.]{0,105}\.", text,
    )
    openings = list(re.finditer(rf"\bApplication Opens: ({_NAMED_DATE})\b", text))
    if not host or not statement or len(openings) != 1 or len(re.findall(r"\bApplication Opens:", text)) != 1:
        return {}
    opened, = openings
    if (not name.startswith(host[1] + " ") or f"({statement[1]}-{statement[2]}) {opened[0]}" not in text
            or _safe_parse_date(f"{statement[1]}, {start.year}") != start
            or _safe_parse_date(f"{statement[2]}, {end.year}") != end
            or not (opening := _safe_parse_date(opened[1])) or opening >= deadline):
        return {}
    facts = dict(organizer=host[1], location=statement[3], mode="in-person", mode_evidence=statement[0],
                 supervised_project_evidence=statement[0], summary=statement[0],
                 application_opens=opening, opening_evidence=opened[0])
    audience = re.search(r"\bThis program is open to students from [^.]{3,140}\.", text)
    if audience:
        facts["eligibility"] = audience[0]
    return facts


_PROGRAMME_LINE = re.compile(
    rf"The program(?:me)? for (?P<year>20\d\d) will run (?P<dow1>{_WEEKDAY}),? "
    rf"(?P<first>{_MONTH_NAME} {_RANGE_DAY}) [-–] (?P<dow2>{_WEEKDAY}),? "
    rf"(?P<last>{_MONTH_NAME} {_RANGE_DAY})\.?", re.I,
)
_ENDPOINTS = re.compile(rf"Program(?:me)? Starts: ({_NAMED_DATE}) \| Ends: ({_NAMED_DATE})\.?", re.I)
_SHORT_DUE = re.compile(rf"Application deadline is ({_MONTH_NAME} {_RANGE_DAY})\.", re.I)
_ADDITIONAL_TERMS = re.compile(
    r"\b(?:not (?:currently |now )?accepting|(?:applications?|registration)(?: portal| form| period| window)? "
    r"(?:(?:will|are|is|now|has|have|been) )*(?:close[sd]?|due|end[sd]?|suspended)|"
    r"responsible for [^.]{0,45}(?:travel|housing|lodging|meals|expenses)|"
    r"at (?:their|your) own expense|self[- ]funded|out.of.pocket|costs?|"
    r"(?:no|without|limited|partial|additional) (?:housing|travel|support|funding|aid)|"
    r"(?:must|will|need to) pay|not (?:covered|included)|(?:submit|apply) (?:before|by))\b", re.I,
)
_HEADINGS = ["h1", "h2", "h3", "h4", "h5", "h6"]


def _section(item, *labels: str) -> bool:
    """Match the owning heading and the next headings without skipping other calls."""
    heading = item.find_previous(_HEADINGS)
    for label in labels:
        if not heading or clean_space(heading.get_text(" ")) != label:
            return False
        heading = heading.find_next(_HEADINGS)
    return True


def _component_list(body, text: str, span: re.Match, name: str) -> dict:
    """The dated list must also contain the mentor assignment and on-campus package."""
    start, end = _season_endpoints(span)
    if not start or not end:
        return {}
    windows = _date_ranges(text, application_window=True)
    if len(windows) != 1:
        return {}
    opening, deadline, dates = windows[0]
    call = f"Applications open {dates}"
    if (not opening < deadline < start or deadline.year != start.year
            or f"{call} Eligibility " not in text or not body.find(["h2", "h3"], string=call)):
        return {}
    items = [item for item in body.select("li") if clean_space(item.get_text(" ")) == span[0]]
    if len(items) != 1 or not _section(items[0], "Program Components", call, "Eligibility", "How to Apply"):
        return {}
    entries = [clean_space(li.get_text(" ")) for li in items[0].parent.select(":scope > li")]
    offers = [m for item in entries if (m := CAMPUS_SUPPORT.fullmatch(item))]
    mentors = [item for item in entries if re.match(r"(?:Selected )?(?:students|participants) will be matched "
                                                    r"with [\w -]{0,45}faculty (?:advisors|mentors)\b", item, re.I)]
    audience = re.search(r"\bEligibility (.{12,700}?) How to Apply\b", text)
    links = [a for a in body.select("a[href]:not([disabled]):not([aria-disabled=true])")
             if "etap.nsf.gov" in a["href"] or re.search(r"\bapply\b", a.get_text(" "), re.I)]
    if (len(offers) != 1 or len(mentors) != 1 or len(links) != 1 or not audience
            or not _section(links[0], "How to Apply")
            or not re.fullmatch(r"https://etap\.nsf\.gov/award/\d+/opportunity/\d+", links[0]["href"])
            or clean_space(links[0].get_text(" ")) != links[0]["href"]):
        return {}
    award, = offers
    host, url = award["host"], links[0]["href"]
    project = re.search(r"\bhosts summer research students in the laboratories of [\w -]{1,50} faculty\b", text)
    if (not name.startswith(host + " ") or f"conduct interdisciplinary research at {host}" not in text
            or f"Apply via the NSF ETAP portal : {url}" not in text
            or not project or re.search(r"\b(?:no longer|not|formerly)\b[^.]{0,25}$", text[:project.start()], re.I)
            or "undergraduate" not in audience[1]):
        return {}
    return dict(start_date=start, end_date=end, application_opens=opening, opening_evidence=call,
                deadline=deadline, deadline_evidence=call, application_link=url, organizer=host,
                eligibility=audience[1], supervised_project_evidence=mentors[0], location=host,
                mode_evidence=project[0], funding_evidence=award[0], funding_type=["stipend", "travel support", "housing"])


def _endpoint_list(page: Page, body, text: str, span: re.Match) -> dict:
    """A short deadline may inherit a year only from a matching, open summer call."""
    start, end = map(_safe_parse_date, span.groups())
    if not start or not end:
        return {}
    edition = f"Summer {start.year} Research Program"
    if (f"{edition} {span[0]}" not in text or f"currently accepting applications for {edition}." not in text
            or _date_ranges(text, application_window=True)):
        return {}
    items = [(li, clean_space(li.get_text(" "))) for li in body.select("li")]
    cutoff = [m for li, item in items if (m := _SHORT_DUE.fullmatch(item)) and _section(li, "Application")]
    overview = [s for li, s in items if _section(li, "Program Overview", "Eligibility", "Application")]
    projects = [s for s in overview if s.startswith("Students perform independent research under the supervision of faculty")]
    labs = [s for s in overview if s.startswith("Participants receive") and "first-hand use of specialized laboratory instrumentation" in s]
    offers = [s for li, s in items if COMPETITIVE_BOARD.fullmatch(s) and _section(li, "Eligibility", "Application")]
    audience = re.search(r"\bEligibility (Undergraduates currently attending .{10,450}? eligible\."
                         r"(?: [^.]{5,130} considered as well\.)?)", text)
    targets = {u for u, label in _links(page, soup=body) if label.startswith("apply ")}
    if (any(len(group) != 1 for group in (cutoff, projects, labs, offers, targets)) or not audience
            or f"Application {cutoff[0][0]}" not in text or not (due := _safe_parse_date(f"{cutoff[0][1]}, {start.year}"))
            or due >= start or not re.search(r"\b(?:program|programme) overview\b", text, re.I)):
        return {}
    host = re.match(r"(University of [A-Z][\w-]+)\b", page.source.name)
    if not host or host[1] not in text or host[1] not in page.text or "laboratory safety" not in labs[0]:
        return {}
    target, = targets
    actions = [(clean_space(a.get_text(" ")).lower(), urljoin(page.url, a["href"]))
               for a in body.select("a[href]:not([disabled]):not([aria-disabled=true])")
               if clean_space(a.get_text(" ")).lower().startswith("apply ")]
    if (target == page.url or not re.fullmatch(r"/(?:urp-)?application/?", urlsplit(target).path)
            or urlsplit(target).netloc != urlsplit(page.url).netloc
            or actions != [("apply now", target), ("apply for the undergraduate research program", target)]):
        return {}
    return dict(start_date=start, end_date=end, deadline=due, deadline_evidence=cutoff[0][0],
                application_link=target, eligibility=audience[1], organizer=host[1], location=page.source.region,
                supervised_project_evidence=projects[0], summary=projects[0], mode_evidence=labs[0],
                funding_evidence=offers[0], funding_type=["stipend", "housing"])


def _labelled_research(page: Page, body, text: str) -> dict:
    if not re.search(r"\bprogram(?:me)? (?:for 20\d\d will run|starts:)", text, re.I):
        return {}
    title = body.select("h1")
    spans = [match for n in body.select("li,p") for pattern in (_PROGRAMME_LINE, _ENDPOINTS)
             if (match := pattern.fullmatch(clean_space(n.get_text(" "))))]
    scope = text.replace("former participants have entered graduate schools", "graduates")
    scope = scope.replace("online application form", "application form")
    if (len(spans) != 1 or len(title) != 1 or not _words(page.source.name).endswith(
            _words(title[0].get_text(" ").replace("&", "and"))) or _date_ranges(page.text)
            or _EXCLUDED.search(scope) or _STOP.search(scope) or _RESTRICTION.search(scope)
            or is_excluded_programme(text) or _all_deadlines(page.text)):
        return {}
    span, = spans
    fields = (_component_list(body, text, span, page.source.name) if span.re == _PROGRAMME_LINE
              else _endpoint_list(page, body, text, span))
    if not fields:
        return {}
    start, end = fields["start_date"], fields["end_date"]
    days = (end - start).days + 1
    weeks = {int(n) for n in re.findall(r"\b(\d{1,2})[- ]week\b", text, re.I)}
    rest = page.text.replace(fields["funding_evidence"], "", 1).replace(fields["deadline_evidence"], "", 1)
    years = {str(start.year), str(fields.get("application_opens", start).year)}
    if (start.year != end.year or not 21 <= days <= 112 or len(weeks) != 1 or abs(7 * weeks.pop() - days) > 3
            or _ADDITIONAL_TERMS.search(rest) or set(re.findall(r"\b20\d\d\b", text)) != years
            or any(int(y) != start.year for y in re.findall(r"\b20\d\d\b", page.title + " " + page.url))
            or re.search(r"[$€£]|\b(?:deadline|applications? (?:are due|open|close)|apply by|stipends?|"
                         r"fees?|tuition|scholarships?|travel expenses|alternative dates|financial support)\b", rest, re.I)):
        return {}
    return dict(fields, title=page.source.name, mode="in-person", funding_available=True,
                funding_scope=fields["funding_evidence"], programme_confirmed=True, registered_cohort=True,
                labelled_period=True, duration_evidence=span[0])


def listed_intake(page: Page, soup: BeautifulSoup) -> tuple[Page, dict] | None:
    """Only reached from a single registered programme. Keep administrative windows separate."""
    domain = (urlsplit(page.url).hostname or "").split(".")
    roots = soup.select("main")
    if len(roots) != 1 or not _usable(page.url) or domain[-1] != "edu" or _CLOSED.search(page.text):
        return None
    body, = roots
    text = clean_space(body.get_text(" "))
    if fields := _labelled_research(page, body, text):
        return replace(page, text=text), fields
    scoped = text.replace(_UNCONFIRMED, "")
    if (not body.select_one("ul, ol") or _STOP.search(scoped) or _EXCLUDED.search(text)
            or _RESTRICTION.search(scoped) or is_excluded_programme(text)
            or len(periods := _date_ranges(text)) != 1 or periods != _date_ranges(page.text)):
        return None
    start, end, span = periods[0]
    days = (end - start).days + 1
    if (not 21 <= days <= 112 or start.year != end.year
            or any(int(y) != start.year for y in re.findall(r"\b20\d\d\b", page.title + " " + page.url))
            or not (call := _application(text, start)) or call != _application(page.text, start)
            or _all_deadlines(text, start) != [(call["deadline"], call["deadline_evidence"])]):
        return None
    for year, day in re.findall(r"\bSummer (20\d\d) applications are due (\w+ \d{1,2})\.", text, re.I):
        if int(year) != start.year or _safe_parse_date(f"{day}, {year}") != call["deadline"]:
            return None
    targets = {a["href"] for a in body.select("a[href]:not([aria-disabled=true])")
               if re.fullmatch(r"Apply(?: Now)?(?: >>)?", clean_space(a.get_text(" ")), re.I)}
    if len(targets) != 1:
        return None
    target, = targets
    if not _usable(target.partition("#")[0]) or target.partition("#")[0] == page.url:
        return None
    # Off-site form destinations may change. Keep the institution's own
    # instructions as the public route unless it hosts the portal itself.
    first_party = (urlsplit(target).hostname or "").endswith("." + ".".join(domain[-2:]))
    portal = target if first_party and _usable(target) else page.url
    name = page.source.name
    facts = (_lab(body, text, page, span, call["deadline_evidence"], days)
             or _residential(body, text, span, days, name)
             or _stay(text, span, name, start, end, call["deadline"]))
    if not facts:
        return None
    offer = facts.get("funding_evidence", "")
    other = page.text.replace(offer, "", 1) if offer else page.text
    if (re.search(r"[$€£]|\b(?:USD|stipends?|fees?|tuition|scholarships?|unpaid|financial aid)\b", other, re.I)
            or (offer and re.match(r" (?:if|only|unless|for (?:some|selected)|depending)\b",
                                    text.partition(offer)[2], re.I))):
        return None
    if offer and offer != _UNCONFIRMED:
        facts.update(funding_available=True, funding_type=["stipend", "housing"], funding_scope=offer)
    if not facts.get("application_opens") and re.search(r"\bapplications? (?:will )?opens?\b", text, re.I):
        return None
    facts.update(title=name, programme_confirmed=True, registered_cohort=True, labelled_period=True,
                 application_link=portal, start_date=start, end_date=end, duration_evidence=span, **call)
    return replace(page, text=text), facts
