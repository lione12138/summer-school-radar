"""Fixed undergraduate research cohorts with a linked calendar or participant guide."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re
from urllib.parse import urljoin, urlsplit

from .date_extraction import _MONTH_NAME, _NAMED_DATE, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import _usable, visible_programme_html
from .evidence import record_origin
from .extract import _deadline_status, _region_priority
from .models import Candidate, Page
from .paired_intake import _AMOUNT, _AWARD_CONFLICT, _STOP
from .parse import is_excluded_programme
from .run_date import current_date
from .stipend_terms import REU_APARTMENTS, REU_CAMPUS, REU_EXTRAS, STATION_HOUSING, STATION_STIPEND
from .topic_taxonomy import classify_topics
from .utils import clean_space


@dataclass(frozen=True)
class _Terms:
    title: str
    host: str
    place: str
    summary: str
    attendance: str
    eligibility: str
    start: date
    end: date
    schedule: str
    due: date
    deadline: str
    award: str
    scope: str
    opens: date | None = None
    opening: str = ""


_CONFLICT = re.compile(
    r"\b(?:archived?|waitlist|waiting list|no longer|self[- ]funded|must pay|"
    r"(?:no|without(?: a)?) (?:housing|stipend|travel|funding)|(?:funding|stipend|housing|travel) "
    r"(?:is |will be )?(?:limited|conditional|unavailable|not \w+)|subject to (?:funding|approval|availability)|"
    r"(?:alternate|optional|multiple|other) (?:sessions?|cohorts?|dates?|tracks?)|"
    r"dates? (?:are )?(?:flexible|to be confirmed))\b", re.I,
)


def _documents(pages):
    # programme_evidence has checked registry identity, freshness and origin.
    urls = {page.url for page in pages}
    if not urlsplit(pages[0].url).netloc.endswith(".edu"):
        return
    bodies = []
    for page in pages:
        if _jsonld_events(page.html) or _STOP.search(page.text) or _AWARD_CONFLICT.search(page.text):
            return
        doc = visible_programme_html(page, keep_navigation=True)
        for node in doc.select("[disabled], [aria-disabled=true]"):
            node.decompose()
        # Department sub-sites sometimes put the only parent link in the header.
        try:
            links = {urljoin(page.url, a["href"]) for a in doc.select("a[href]") if a.get_text(strip=True)}
        except ValueError:
            return
        sections = doc.select("main, section.wpb-content-wrapper")
        if len(sections) != 1 or not urls - {page.url} <= links:
            return
        text = clean_space(sections[0].get_text(" "))
        if not text or text not in page.text or is_excluded_programme(text) or _CONFLICT.search(text):
            return
        bodies.append((doc, text))
    return bodies


def _actions(doc, label="Apply Now"):
    return {a["href"] for a in doc.select("a[href]") if clean_space(a.get_text(" ")) == label}


def _calendar(root, details, bodies):
    """Student and reference deadlines follow separate dates in a date-first timeline."""
    (home, intro), (guide, text) = bodies
    title = root.title
    forms = _actions(home)
    if (not title.endswith(" REU") or details.title != "Eligibility & Dates – " + title
            or not all(d.h1 and clean_space(d.h1.get_text(" ")) == title for d in (home, guide))
            or forms != _actions(guide) or len(forms) != 1
            or not re.fullmatch(r"https://docs\.google\.com/forms/d/e/[\w-]+/viewform", next(iter(forms)))):
        return
    summary = re.search(rf"Summer Research in {re.escape(title[:-4])} at the (University of [\w -]+) "
                        r"\(([A-Z]+@[A-Z]+)\) A paid 10-week summer research experience at the \1 "
                        r"for undergraduates [^.]+\.", intro)
    timeline = re.search(rf"(({_NAMED_DATE}) Application open now) (({_NAMED_DATE}) Student application deadline) "
                         rf"({_NAMED_DATE}) Recommendation deadline", intro)
    spans = _date_ranges(text)
    if (not summary or root.source.name != f"{summary[1]} {title}" or not timeline
            or timeline[0] not in text or len(spans) != 1 or _date_ranges(intro)
            or "10 weeks of mentored lab research Paid stipend, housing, and travel" not in intro
            or f"Now accepting applications through {timeline[4]}." not in intro):
        return
    start, end, quote = spans[0]
    opens, due, reference = (_safe_parse_date(timeline[i]) for i in (2, 4, 5))
    host, code = summary.groups()
    attendance = f"who can take part in person for the full program, {quote}."
    eligibility = re.search(re.escape(code) + r" is open to undergraduate students who are [^!?]{10,165}?"
                            rf"after summer {start.year}, and " + re.escape(attendance), text)
    benefit = REU_CAMPUS.search(text)
    if (not all((opens, due, reference, eligibility, benefit)) or not due < reference < start
            or benefit[2] != code.split("@")[1]
            or f"The program runs {quote}." not in text or not 66 <= (end - start).days + 1 <= 70):
        return
    # Remove the matched calendar before checking for other calls. A generic
    # deadline detector would pair "Student application deadline" with the next date.
    for body in (intro, text):
        rest = body.replace(timeline[0], "", 1).replace(quote, "").replace(
            f"Now accepting applications through {timeline[4]}.", "")
        if _all_deadlines(rest) or re.search(rf"{_NAMED_DATE}|application (?:open|deadline)", rest, re.I):
            return
    return _Terms(title, host, host, summary[0], attendance, eligibility[0], start, end, quote,
                  due, f"{timeline[1]} {timeline[3]}", benefit[0], "", opens, timeline[1])


def _laboratory(root, application, details, bodies):
    """The programme description, application instructions and residence guide share a department."""
    (home, intro), (call, text), (support, benefits) = bodies
    day = rf"{_MONTH_NAME} \d{{1,2}},\s*20\d\d"
    heading = re.search(r"(Summer Research Experience for Undergraduates \(REU\) in ([\w -]+?)) "
                        rf"(({day}) [–-] ({day})) The (Department of [\w -]+) at ([\w -]+ University),", intro)
    if not heading:
        return
    title, field, quote, first, last, dept, host = heading.groups()
    suffix = f" – {dept} | " + "".join(word[0] for word in host.split())
    if (root.source.name != f"{host} {field} REU" or root.title != "Program Description" + suffix
            or application.title != "How to Apply" + suffix or details.title != "What Participants Receive" + suffix
            or not all(d.h1 and clean_space(d.h1.get_text(" ")) == host for d in (home, call, support))):
        return
    zone = ".".join(urlsplit(root.url).netloc.split(".")[-2:])
    portal = re.search(r"To apply, please click the link and submit the online application form (https://\S+)", text)
    forms = _actions(call, portal[1]) if portal else set()
    if (len(forms) != 1 or not all(_usable(u) and urlsplit(u).netloc.endswith("." + zone)
                                  and "reu" in urlsplit(u).path.lower() for u in [portal[1], *forms])):
        return
    # Without the space after the comma, dateutil interprets 2027 as 20:27
    # and silently supplies the system year.
    start, end = (_safe_parse_date(d.replace(",", " ")) for d in (first, last))
    cutoff = re.search(rf"ALL MATERIALS SHOULD BE RECEIVED IN OUR OFFICE BY ({_NAMED_DATE})", text, re.I)
    if (not start or not end or not 66 <= (end - start).days + 1 <= 70 or not cutoff
            or not (due := _safe_parse_date(cutoff[1])) or "for ten weeks each summer." not in intro):
        return
    eligibility = re.search(rf"Students who will graduate at the end of the Spring {start.year} term are not eligible "
                            r"for this program\. Participants must be either U\.S\. citizens or permanent residents "
                            r"of the U\.S\. or its possessions \(NSF requirement\)\.", text)
    summary = re.search(r"Each student is assigned to a specific faculty member[’']s research laboratory, "
                        r"where the student works closely with the faculty mentor[^.]+\.", intro)
    award = REU_APARTMENTS.search(benefits)
    costs = REU_EXTRAS.search(benefits)
    rest = " ".join((intro.replace(quote, "", 1), text.replace(cutoff[0], "", 1), benefits))
    if (not all((eligibility, summary, award, costs))
            or _date_ranges(rest) or _all_deadlines(rest)
            or re.search(rf"{day}|\bdeadline\b|applications? (?:open|due|close)", rest, re.I)):
        return
    return _Terms(title, host, host, summary[0], summary[0], eligibility[0], start, end, quote,
                  due, cutoff[0], award[0], costs[0])


def _itinerary(doc):
    rows = [clean_space(row.get_text(" ")) for row in doc.select("main table tr")]
    if len(rows) != 8 or rows[0] != "Dates Activity":
        return
    opens = re.fullmatch(rf"({_NAMED_DATE}) Application opens", rows[1])
    due = re.fullmatch(rf"({_NAMED_DATE}) Application deadline", rows[2])
    if not opens or not due or not (first := _safe_parse_date(opens[1])) or not (last := _safe_parse_date(due[1])):
        return
    place = re.search(r" Program orientation in ([A-Z][a-z]+)$", rows[5])
    if not place:
        return
    phases = []
    labels = (place[0], " Research and Extension experience at stations", f" Final capstone & symposium in {place[1]}")
    for line, label in zip(rows[5:], labels):
        spans = _date_ranges(line)
        if len(spans) != 1 or line != spans[0][2] + label:
            return
        phases.append(spans[0])
    start, end = phases[0][0], phases[-1][1]
    if (not 75 <= (end - start).days + 1 <= 79
            or any(not 1 <= (b[0] - a[1]).days <= 3 for a, b in zip(phases, phases[1:]))):
        return
    return first, rows[1], last, rows[2], start, end, " ".join(rows[5:])


def _stations(root, application, details, bodies):
    """A single compulsory itinerary, not a set of selectable sessions."""
    (home, intro), (call, text), (_, benefits) = bodies
    dates = _itinerary(home)
    forms = _actions(call)
    if not dates or dates != _itinerary(call) or len(forms) != 1 or forms != _actions(call, "Submit Your Application"):
        return
    opening, first, due, deadline, start, end, schedule = dates
    zone = urlsplit(root.url).netloc.split(".")[-2]
    title = re.fullmatch(r'("([\w -]+)" Research and Extension Experiences for Undergraduates \(REEU\))'
                         r" (\| .+)", root.title)
    if (not title or application.title != "REEU How to Apply " + title[3]
            or details.title != "REEU Student Support " + title[3]
            or not re.fullmatch(rf"https://{re.escape(zone)}\.qualtrics\.com/jfe/form/SV_\w+", next(iter(forms)))):
        return
    name = re.escape(title[2])
    summary = re.search(name + r" \([^)]+\) is a paid summer undergraduate research and Extension program "
                        r"at ([\w -]+ University) \(([A-Z]+)\) [^.]+\.", intro)
    if (not summary or root.source.name != f"{summary[1]} {title[2]} REEU" or title[2] not in text
            or f"Paid Summer Research Experience | Summer {start.year}" not in intro
            or "Conduct faculty-mentored research" not in intro):
        return
    attendance = re.search(rf"an immersive 11-week experience at ({summary[2]} Branch Experiment Stations "
                           r"located across [A-Z][a-z]+)\. The program begins [^.]+travel to their host stations [^.]+\.", intro)
    eligibility = re.search(r"Applicants must be: currently enrolled as an undergraduate student at "
                            + re.escape(summary[1]) + r" [^.]+available for the full 11-week summer program\.", text)
    award = STATION_STIPEND.search(benefits)
    scope = STATION_HOUSING.search(benefits)
    if (not all((attendance, eligibility, award, scope)) or eligibility[0] not in intro
            or award[1] != title[2] or f"orientation in {scope[1]} " not in schedule
            or len(_AMOUNT.findall(award[0])) != 1):
        return
    for body in (intro, text, benefits):
        rest = body.replace(first, "", 1).replace(deadline, "", 1).replace(schedule, "", 1)
        for month in re.findall(rf"will open in ({_MONTH_NAME} 20\d\d)", rest, re.I):
            if _safe_parse_date(f"1 {month}") != opening.replace(day=1):
                return
        if (_date_ranges(rest) or _all_deadlines(rest)
                or re.search(rf"{_NAMED_DATE}|\bdeadline\b|applications? (?:opens?|due|close)\b", rest, re.I)):
            return
    return _Terms(title[1], summary[1], attendance[1], summary[0], attendance[0], eligibility[0],
                  start, end, schedule, due, f"{first} {deadline}", award[0], scope[0], opening, first)


def reu_documents(root: Page, application: Page | None, details: Page | None, profile: dict) -> Candidate | None:
    pages = (root, application, details) if application else (root, details)
    if not details or not (bodies := _documents(pages)):
        return None
    if not application:
        terms = _calendar(root, details, bodies)
    elif "(REEU)" in root.title:
        terms = _stations(root, application, details, bodies)
    else:
        terms = _laboratory(root, application, details, bodies)
    if not terms:
        return None
    start, end, due = terms.start, terms.end, terms.due
    if (not due < start or not start.year == end.year == due.year or not 5 <= start.month <= 6
            or (terms.opens and not terms.opens < due)):
        return None
    for doc, (_, body) in zip(pages, bodies):
        rest = body.replace(terms.award, "", 1).replace(terms.opening, "", 1)
        if _AMOUNT.search(rest) or any(y != str(start.year) for y in re.findall(r"\b20\d\d\b", doc.title + " " + rest)):
            return None
    source = root.source
    topics = classify_topics(terms.title, bodies[0][1], profile.get("preferred_topics", []))
    status = "not_open" if terms.opens and current_date() < terms.opens else _deadline_status(due)
    row = Candidate(
        title=terms.title, organizer=terms.host, type="summer_research_programme",
        source_layer=source.layer, registry_id=source.source_id, region_priority=_region_priority(source.region, profile),
        source_url=root.url, application_link=(application or root).url, mode="in-person", mode_evidence=terms.attendance,
        location=terms.place, eligibility=terms.eligibility, target_level="undergraduate", summary=terms.summary,
        start_date=start, end_date=end, duration_days=(end - start).days + 1, duration_evidence=terms.schedule,
        deadline=due, deadline_evidence=terms.deadline, application_opens=terms.opens, opening_evidence=terms.opening,
        deadline_status=status, fee="", fee_eur=None, funding_available=True, funding_evidence=terms.award,
        funding_scope=terms.scope or terms.award, funding_type=["stipend", "housing"],
        topic_keywords=topics.primary + topics.secondary, primary_topics=topics.primary,
        secondary_topics=topics.secondary, topic_evidence=topics.evidence, recommendation_reason="", risk_points="",
        extraction_confidence=1.0,
    )
    for field in ("summary", "organizer", "location", "title"):
        record_origin(row, field, root.url)
    for field in ("duration", "start_date", "end_date", "mode"):
        record_origin(row, field, root.url if application else details.url)
    for field in ("application_link", "deadline", "application_opens", "opening_evidence"):
        if getattr(row, field):
            record_origin(row, field, (application or root).url)
    record_origin(row, "eligibility", (application or details).url)
    record_origin(row, "funding", details.url)
    if terms.scope:
        row.evidence_excerpts["funding_scope"] = terms.scope
    return row
