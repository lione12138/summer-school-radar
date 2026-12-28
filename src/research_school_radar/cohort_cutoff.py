"""A repeated student call corroborates a cutoff missed by a single date label."""
from __future__ import annotations

from datetime import date
import re

from .date_extraction import _NAMED_DATE, _SEP, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import visible_programme_html
from .models import Page
from .run_date import current_date
from .stipend_terms import COMPLETION, COSTS, GRANT, WEEKLY, weekly_totals_match
from .urls import safe_external_url
from .utils import clean_space


_CONFLICT = re.compile(
    r"\b(?:closed|cancelled|canceled|postponed|suspended|no longer|not accepting|"
    r"provisional|tentative|subject to|not guaranteed|unpaid|tuition|fees?|"
    r"prior offerings?|previous editions?|no applications|not open|withdrawn|"
    r"will not (?:be paid|receive)|extension|extended|if funds permit|"
    r"remote(?:ly)?|hybrid|virtual|online|(?:secondary|high)[- ]school|"
    r"not (?:funded|offered|available|eligible for funding|covered|provided)|"
    r"no (?:funding|stipend|housing)|(?:registration|application) (?:closes?|deadline)|"
    r"deadline|flexible dates|faculty proposals?|(?:faculty|staff|mentor) application|"
    r"apply for (?:a |our )?degree|admissions? to (?:a |the )?(?:phd|degree|doctoral|master)|"
    r"(?:full[- ]time )?degree program(?:me)? applications?)\b|"
    r"\b(?:\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|20\d{2}-\d{2}-\d{2})\b", re.I,
)
_PRIORITY = re.compile(
    rf"\bFor full consideration, (?:please submit your application by|applications must be received by) "
    rf"({_NAMED_DATE}) ?\.", re.I,
)


def _text(tag) -> str:
    return clean_space(tag.get_text(" "))


def _valid(page: Page, text: str, data: dict, period) -> bool:
    start, end, _ = period
    if not data or not data.get("deadline") or not data["deadline"] < start <= end:
        return False
    # A remote information session and a hybrid simulation are not attendance options.
    context = re.sub(r"Virtual Information Sessions|hybrid simulations|"
                     r"projects not funded by one of these other sources\.", "", text)
    return (not _CONFLICT.search(context) and not _jsonld_events(page.html)
            and page.url == page.source.url and page.source.programme_key and not page.stale_if_error
            and page.source.layer in {"1", "1.5"} and 21 <= (end - start).days <= 112 and start.year == end.year
            and all(quote in page.text for key, value in data.items()
                    if isinstance(value, str) and key.endswith("_evidence") for quote in value.split(" … "))
            and all(d == data["deadline"] for d, _ in _all_deadlines(text, start)))


def _links(soup, pattern: str) -> list[str]:
    return [safe_external_url(a["href"]) for a in soup.select("a[href]") if re.fullmatch(pattern, _text(a), re.I)]


def _summary(soup, pattern: str, fallback: str) -> str:
    return next((_text(p) for p in soup.select("p") if 65 <= len(_text(p)) <= 460
                 and re.search(pattern, _text(p), re.I) and "@" not in _text(p)), fallback)


def _window(soup, text: str, period, as_of: date | None) -> dict:
    start, end, span = period
    # Compare both complete application windows, independently of office hours.
    dates = re.findall(rf"\bApplication (?:Window|dates:?) ({_NAMED_DATE})\s*{_SEP}\s*({_NAMED_DATE})", text, re.I)
    headings = {_text(h).lower(): h for h in soup.select("h2,h3,h4")}
    if len(dates) != 2 or dates[0] != dates[1] or "application window" not in headings or "application dates" not in headings:
        return {}
    opening, cutoff = map(_safe_parse_date, dates[0])
    if not opening or not cutoff or not 0 < (cutoff - opening).days < 365 or cutoff.year != start.year:
        return {}
    notice = headings["application window"].find_next_sibling()
    eligibility = next((h.find_next_sibling() for name, h in headings.items() if name.startswith("program eligibility")), None)
    confirmation = headings["application dates"].find_next_sibling()
    portal = _links(soup, r"apply here!?")
    if (not notice or not eligibility or not confirmation or len(portal) != 2 or len(set(portal)) != 1
            or not portal[0].startswith("https://") or not all(d in _text(notice) for d in dates[0])
            or not all(d in _text(confirmation) for d in dates[0])
            or len(re.findall(r"Application Portal Apply here!?", text, re.I)) != 2
            or not re.search(rf"\bProgram Dates {re.escape(span)}\b", text)
            or not re.search(rf"\bFaculty Hosts & Projects {start.year}\b", text)):
        return {}
    # Ignore only the explicitly labelled timed office hours and information events.
    dated = re.sub(rf"{_NAMED_DATE} \| \d{{1,2}}(?:am|pm)-\d{{1,2}}(?:am|pm)", "", text, flags=re.I)
    if any(_safe_parse_date(d) not in {opening, cutoff, start, end} for d in re.findall(_NAMED_DATE, dated, re.I)):
        return {}
    subject = re.search(r"\b(\d{1,2})-week summer research experience in (?:a|an) ([\w -]{3,70}) lab group\b", text)
    campus = re.search(r"\bcohort events on ([\w -]{2,60})['’]s campus\b", text)
    name = _text(soup.h1) if len(soup.select("h1")) == 1 else ""
    code = re.search(r"Undergraduate Research Fellowship \(([A-Z]{2,10})\)$", name)
    money = COSTS.search(text)
    stipend = COMPLETION.search(text)
    if (not code or not subject or not campus or not money or not stipend or text.count("$") != 1
            or int(money[1]) != start.year or money[2] != code[1] or money[3] != subject[2]
            or not subject[2].startswith(campus[1] + " ")
            or abs((end - start).days - int(subject[1]) * 7) > 1
            or not re.search(r"\bmentorship\b", text, re.I)
            or not re.search(r"\bundergraduate student\b", _text(eligibility), re.I)
            or "fully available for the entirety" not in _text(eligibility)):
        return {}
    today = as_of or current_date()
    quote = f"{_text(headings['application window'])} {_text(notice)}"
    return dict(title=name, organizer=money[3], location=campus[1] + "'s campus", mode="in-person",
                fee="", fee_eur=None,
                mode_evidence=subject[0] + " … " + campus[0], application_opens=opening, opening_evidence=quote,
                deadline=cutoff, deadline_evidence=quote,
                deadline_status="not_open" if today < opening else "open" if today <= cutoff else "closed",
                eligibility=_text(eligibility), summary=_summary(soup, r"summer research program", subject[0]),
                topic_text=subject[0],
                funding_available=True, funding_type=["stipend", "accommodation support", "travel grant"],
                funding_evidence=money[0] + " … " + stipend[0], funding_scope=money[0] + " " + stipend[0])


def _priority_dates(text: str, period) -> tuple[date, str] | None:
    start, end, _ = period
    priority = list(_PRIORITY.finditer(text))
    due = re.findall(rf"\bApplication form ?\. Due ({_NAMED_DATE})\.", text)
    dates = [m[1] for m in priority] + due
    if not priority or len(dates) != 2 or len(set(dates)) != 1:
        return None
    cutoff = _safe_parse_date(dates[0])
    if (not cutoff or cutoff.year != start.year or not cutoff < start
            or any(_safe_parse_date(day) not in {start, end, cutoff}
                   for day in re.findall(_NAMED_DATE, text, re.I))):
        return None
    return cutoff, priority[0][0]


def repeated_call(page: Page, soup, text: str, period, as_of: date | None = None) -> dict:
    if "Application Window" in text:
        facts = _window(soup, text, period, as_of)
        return facts if _valid(page, text, facts, period) else {}
    if not (dates := _priority_dates(text, period)):
        return {}
    start, end, _ = period
    forms = _links(soup, r"application form\.?")
    headings = [_text(h) for h in soup.select("h1")]
    placement = re.search(r"Students will be assigned directly to individual faculty members\.", text)
    award = GRANT.search(text)
    late = re.search(r"Applications received after this date [^.]{5,100}\.", text)
    host = re.search(r"\b([A-Z][\w'-]+ University) has [^.]{5,90}summer undergraduate research\b", text)
    venue = re.search(r"\bLocation in ([\w -]{3,45}) Our location\b", text)
    if (not placement or not award or not late or not host or not venue or text.count("$") != 1
            or abs((end - start).days + 1 - int(award[2]) * 7) > 2
            or len(forms) != 2 or len(set(forms)) != 1 or not forms[0].startswith("https://")
            or len(headings) != 2 or not headings[0].startswith(host[1].split()[0])
            or headings[1] != f"Summer Research Program {start.year}"
            or "at campus-wide poster session" not in text or "Research Areas" not in text):
        return {}
    subjects = text.partition("Research Areas")[2].partition("Stipend:")[0].strip()
    if not subjects or len(subjects) > 600:
        return {}
    summary = _summary(soup, re.escape(placement[0]), placement[0])
    facts = dict(title=" ".join(headings), deadline=dates[0], deadline_evidence=dates[1], organizer=host[1],
                 summary=" ".join([summary, dates[1], late[0]]), mode="in-person", location=venue[1],
                 topic_text=headings[0] + " " + subjects,
                 mode_evidence="at campus-wide poster session", funding_available=True,
                 funding_type=["stipend", "accommodation support"], funding_evidence=award[0], funding_scope=award[0])
    return facts if _valid(page, text, facts, period) else {}


def undergraduate_context(page: Page, period) -> tuple[str, dict] | None:
    """Remove only an enrolment criterion in a fully documented on-site REU."""
    soup = visible_programme_html(page)
    text = _text(soup)
    start, end, span = period
    if not (dates := _priority_dates(text, period)) or _date_ranges(text) != [period]:
        return None
    links = _links(soup, r"https://etap\.nsf\.gov/award/\d+/opportunity/\d+")
    audience = re.search(r"Who should apply\? (.{40,900}?) When is the program\?", text)
    residence = re.search(rf"Where is the program\? (.{{2,80}} University) in ([\w -]{{2,34}}, [A-Z]{{2}}) "
                          rf"The {start.year} Research Experience for Undergraduates \(REU\) is an onsite program\.", text)
    project = re.search(r"Each student will be associated with a specific research project, "
                        r"where they will work closely with their faculty research mentor[^.]{0,80}\.", text)
    award = WEEKLY.search(text)
    if not audience or not residence or not project or not award or len(links) != 1 or span not in text:
        return None
    criterion = re.search(r"\bBe majoring in [\w -]{2,65} undergraduate degree programs "
                          r"\(baccalaureate or associate and part-time or full-time\)", audience[1])
    if (not criterion or criterion[0] not in page.text or page.text.count(criterion[0]) != 1
            or not re.fullmatch(r"https://etap\.nsf\.gov/award/\d+/opportunity/\d+", links[0])
            or f"apply at: {links[0]}" not in text or text.count("$") != 5
            or not weekly_totals_match(award, (end - start).days + 1)):
        return None
    title = page.title.partition(" | " + residence[1])[0]
    summary = _summary(soup, r"In this REU, students will work", project[0])
    focus = re.search(r"\bResearch projects will focus on [^.]{10,180}\.", text)
    facts = dict(title=title, organizer=residence[1],
                 deadline=dates[0], deadline_evidence=dates[1], eligibility=audience[1],
                 mode="in-person", mode_evidence=residence[0], location=residence[2],
                 summary=summary + " " + dates[1], topic_text=" ".join([title, summary, focus[0] if focus else ""]),
                 application_link=links[0], funding_available=True, funding_evidence=award[0], funding_scope=award[0],
                 funding_type=["stipend", "travel grant", "accommodation support"])
    if _valid(page, text, facts, period):
        return page.text.replace(criterion[0], "", 1), facts
    return None
